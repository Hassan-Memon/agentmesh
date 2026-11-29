// Shapes returned by the gateway REST API and pushed over the /runs WebSocket namespace.

export type RunStatus = 'QUEUED' | 'RUNNING' | 'WAITING_APPROVAL' | 'COMPLETED' | 'FAILED' | 'REJECTED' | 'CANCELLED';

export const TERMINAL_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>(['COMPLETED', 'FAILED', 'REJECTED', 'CANCELLED']);

export type RunEventType =
  | 'RUN_STARTED'
  | 'NODE_STARTED'
  | 'NODE_FINISHED'
  | 'TOKEN_USAGE'
  | 'INTERRUPT'
  | 'RESUMED'
  | 'DONE'
  | 'FAILED'
  | 'LOG'
  | 'CANCELLED'
  | 'BUDGET_EXCEEDED'
  | 'TOOL_CALL'
  | 'TOOL_RESULT';

/** Characters accepted as a run's input (gateway StartRunDto and runtime RUN_MAX_INPUT_CHARS). */
export const MAX_RUN_INPUT_CHARS = 8000;

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface Agent {
  name: string;
  description: string;
  version: string;
  capabilities: string[];
  requiresApproval: boolean;
}

export interface Run {
  id: string;
  agent: string;
  input: string;
  status: RunStatus;
  metadata: Record<string, string> | null;
  output: Record<string, unknown> | null;
  interrupt: Record<string, unknown> | null;
  usage: TokenUsage | null;
  error: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface RunEvent {
  runId: string;
  agent: string;
  type: RunEventType;
  node: string;
  seq: number;
  timestamp: string;
  payload: Record<string, unknown>;
  usage: TokenUsage | null;
  /** Echo of the run's metadata (the gateway always sends it; older events may omit it). */
  metadata?: Record<string, string>;
}

export interface KnowledgeHit {
  id: string;
  content: string;
  /** Cosine similarity; compare it with SearchResult.minScore, not across embedding models. */
  score: number;
  title: string;
  source: string;
  heading: string;
  chunkIndex: number;
}

export interface SearchResult {
  hits: KnowledgeHit[];
  minScore: number;
  embeddingModel: string;
  durationMs: number;
}

export interface KnowledgeStats {
  namespace: string;
  documents: number;
  chunks: number;
  embeddingModel: string;
  embeddingDim: number;
  minScore: number;
  store: string;
  limits: Record<string, number>;
}

export interface IngestResult {
  source: string;
  title: string;
  outcome: 'inserted' | 'replaced' | 'unchanged';
  chunks: number;
  chars: number;
  docHash: string;
}

export interface Tool {
  name: string;
  description: string;
  sideEffect: boolean;
  requiresApproval: boolean;
  parameters: Record<string, unknown>;
}
