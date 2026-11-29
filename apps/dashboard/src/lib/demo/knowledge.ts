// In-browser stand-in for the knowledge API, used when NEXT_PUBLIC_DEMO_MODE=1.
//
// Same contract as the gateway (apps/gateway/src/knowledge), same limits and error messages,
// but scoring is a word-overlap cosine in the browser instead of an embedding model. It is the
// equivalent of the runtime's offline "stub:hash" backend: enough to show the page working, not
// a claim about retrieval quality. The measured numbers are in docs/evals/retrieval-report.md.
import { ApiError } from '../errors';
import type { IngestResult, KnowledgeHit, KnowledgeStats, SearchResult, Tool } from '../types';

const LIMITS = {
  max_document_chars: 50_000,
  max_chunks_per_document: 120,
  max_chunks_total: 5000,
  max_query_chars: 500,
  max_results: 10,
  chunk_chars: 900,
  chunk_overlap_chars: 120,
  max_title_chars: 200,
  run_max_input_chars: 8000,
  agent_max_tool_steps: 6,
  agent_max_tool_calls_per_step: 4,
  tool_output_max_chars: 4000,
  tool_timeout_seconds: 20,
};
const MIN_SCORE = 0.12;

interface Doc {
  title: string;
  source: string;
  content: string;
}

const docs: Doc[] = [
  {
    title: 'Architecture: gRPC between gateway and runtime',
    source: 'seed://architecture-grpc',
    content:
      'AgentMesh runs each LangGraph agent inside a Python runtime that exposes a gRPC AgentService. The TypeScript gateway calls StartRun and receives a server stream of RunEvent messages.',
  },
  {
    title: 'Event bus and routing keys',
    source: 'seed://event-bus',
    content:
      'Every node start, node finish, token usage report, interrupt and completion is published to a RabbitMQ topic exchange named agentmesh.events with routing key run.<run_id>.<type>. Kafka or Redpanda can replace RabbitMQ behind the same bus interface.',
  },
  {
    title: 'Human in the loop',
    source: 'seed://human-in-the-loop',
    content:
      'Human-in-the-loop approval uses LangGraph interrupt(). The reviewer agent pauses, the gateway marks the run waiting_approval, and POST /runs/:id/approve resumes the graph from its Postgres checkpoint with Command(resume=...).',
  },
  {
    title: 'Cancellation, token budgets and recovery after a restart',
    source: 'seed://cancel-budget-recovery',
    content:
      'A run waiting for approval survives a runtime restart: the run record is rebuilt from the LangGraph checkpoint. A running run can be cancelled mid model call. A token budget caps the spend of a run and ends it with BUDGET_EXCEEDED.',
  },
  {
    title: 'Memory and context strategy',
    source: 'seed://memory-strategy',
    content:
      'Short-term memory is LangGraph state, episodic memory is the checkpoint history in Postgres, and semantic memory is a pgvector table with an HNSW cosine index instead of a dedicated vector database. A context budgeter trims messages by token count.',
  },
  {
    title: 'Tools and exactly-once effects',
    source: 'seed://tools',
    content:
      'The engineer agent calls typed tools. knowledge_search and calculator are read-only. record_note writes data, so it needs human approval and carries an idempotency key: a retry, a replayed node or a restart cannot write the note twice.',
  },
];

export const DEMO_TOOLS: Tool[] = [
  {
    name: 'knowledge_search',
    description: 'Search the project knowledge base. Returns passages with title, source and a similarity score. Read-only.',
    sideEffect: false,
    requiresApproval: false,
    parameters: { type: 'object', properties: { query: { type: 'string' }, k: { type: 'integer' } }, required: ['query'] },
  },
  {
    name: 'calculator',
    description: 'Evaluate an arithmetic expression exactly. Deterministic; no side effects.',
    sideEffect: false,
    requiresApproval: false,
    parameters: { type: 'object', properties: { expression: { type: 'string' } }, required: ['expression'] },
  },
  {
    name: 'record_note',
    description: "Save a note to the project's shared memory. Writes data: a human approves the call before it runs.",
    sideEffect: true,
    requiresApproval: true,
    parameters: { type: 'object', properties: { title: { type: 'string' }, body: { type: 'string' } }, required: ['title', 'body'] },
  },
];

const STOP = new Set('a an the of to in is it and or for with on at by be as do does how what why when where which who i my our if not'.split(' '));

function words(text: string): Map<string, number> {
  const counts = new Map<string, number>();
  for (const w of text.toLowerCase().match(/[a-z0-9]+/g) ?? []) {
    if (!STOP.has(w)) counts.set(w, (counts.get(w) ?? 0) + 1);
  }
  return counts;
}

function cosine(a: Map<string, number>, b: Map<string, number>): number {
  let dot = 0;
  for (const [w, n] of a) dot += n * (b.get(w) ?? 0);
  const norm = (m: Map<string, number>) => Math.sqrt([...m.values()].reduce((s, n) => s + n * n, 0)) || 1;
  return dot / (norm(a) * norm(b));
}

export function demoKnowledgeStats(): KnowledgeStats {
  return {
    namespace: 'knowledge',
    documents: docs.length,
    chunks: docs.length,
    embeddingModel: 'demo:word-overlap (browser)',
    embeddingDim: 0,
    minScore: MIN_SCORE,
    store: 'InMemorySemanticMemory',
    limits: { ...LIMITS },
  };
}

export function demoSearch(body: { query: string; k?: number; minScore?: number }): SearchResult {
  const query = (body.query ?? '').trim();
  if (!query) throw new ApiError('query is required', 400);
  if (query.length > LIMITS.max_query_chars) {
    throw new ApiError(`query is ${query.length} characters; the limit is ${LIMITS.max_query_chars}`, 413);
  }
  const started = performance.now();
  const floor = body.minScore ?? MIN_SCORE;
  const q = words(query);
  const hits: KnowledgeHit[] = docs
    .map((d, i) => ({
      id: `demo-${i}`,
      content: `${d.title}\n${d.content}`,
      score: cosine(q, words(`${d.title} ${d.content}`)),
      title: d.title,
      source: d.source,
      heading: '',
      chunkIndex: 0,
    }))
    .filter((h) => h.score >= floor)
    .sort((a, b) => b.score - a.score)
    .slice(0, Math.min(body.k ?? 4, LIMITS.max_results));
  return { hits, minScore: floor, embeddingModel: 'demo:word-overlap (browser)', durationMs: Number((performance.now() - started).toFixed(1)) };
}

export function demoIngest(body: { title: string; text: string; source?: string }): IngestResult {
  const title = (body.title ?? '').trim();
  const text = (body.text ?? '').trim();
  if (!title) throw new ApiError('title is required', 400);
  if (!text) throw new ApiError('text is required', 400);
  if (title.length > LIMITS.max_title_chars) throw new ApiError(`title is ${title.length} characters; the limit is ${LIMITS.max_title_chars}`, 413);
  if (text.length > LIMITS.max_document_chars) {
    throw new ApiError(`document is ${text.length} characters; the limit is ${LIMITS.max_document_chars}`, 413);
  }
  const source = body.source?.trim() || `upload://${title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`;
  const existing = docs.findIndex((d) => d.source === source);
  const doc = { title, source, content: text };
  let outcome: IngestResult['outcome'] = 'inserted';
  if (existing >= 0) {
    outcome = docs[existing]!.content === text && docs[existing]!.title === title ? 'unchanged' : 'replaced';
    docs[existing] = doc;
  } else {
    docs.push(doc);
  }
  return { source, title, outcome, chunks: 1, chars: text.length, docHash: String(text.length) };
}
