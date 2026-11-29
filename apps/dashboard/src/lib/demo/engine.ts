// In-browser stand-in for the gateway + agent runtime, used when NEXT_PUBLIC_DEMO_MODE=1.
//
// It reproduces the real contract rather than inventing a new one:
//   * REST shapes and errors follow apps/gateway/src/runs (202 bodies, 404 / 409 / 400 messages)
//   * RunEvents follow services/agent-runtime/agentmesh_runtime/runs/engine.py: one per-run seq
//     counter that keeps counting across StartRun and ResumeRun, the same payloads per type
//   * status transitions follow RunsService.applyStatus in the gateway
//
// Runs live in sessionStorage so a refresh keeps them, including runs that are mid-flight: each
// future event is stored with the wall-clock time it is due and rescheduled on load.
import { ApiError } from '../errors';
import {
  MAX_RUN_INPUT_CHARS,
  TERMINAL_STATUSES,
  type Agent,
  type IngestResult,
  type KnowledgeStats,
  type Run,
  type RunEvent,
  type RunEventType,
  type RunStatus,
  type SearchResult,
  type TokenUsage,
  type Tool,
} from '../types';
import { demoIngest, demoKnowledgeStats, demoSearch, DEMO_TOOLS } from './knowledge';
import {
  APPROVAL_QUESTION,
  DEMO_AGENTS,
  engineerData,
  researcherNodes,
  reviewerReview,
  SEED_INPUTS,
  summarizeUpdate,
  TOOL_STEPS_LIMIT,
  writerNodes,
  type DemoToolCall,
  type EngineerData,
  type NodeResult,
} from './data';

const STORAGE_KEY = 'agentmesh-demo-v1';
const AGENT_NAME = /^[a-z][a-z0-9_-]{1,63}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

/** An event the simulated runtime will emit at wall-clock time `at` (ms since epoch). */
interface Pending {
  at: number;
  type: RunEventType;
  node: string;
  payload: Record<string, unknown>;
  usage: TokenUsage | null;
}

interface State {
  v: 1;
  runs: Run[];
  events: Record<string, RunEvent[]>;
  pending: Record<string, Pending[]>;
}

type Listener = (event: RunEvent) => void;

const isBrowser = typeof window !== 'undefined';
let state: State | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<Listener>();

// ---------------------------------------------------------------------------- public API
// Same signatures as `api` in ../api.ts.

export const demoApi = {
  agents: async (): Promise<Agent[]> => {
    await latency();
    return clone(DEMO_AGENTS);
  },

  runs: async (limit = 50): Promise<Run[]> => {
    await latency();
    const s = ensure();
    return clone([...s.runs].sort((a, b) => b.createdAt.localeCompare(a.createdAt)).slice(0, Math.min(limit, 200)));
  },

  run: async (id: string): Promise<Run> => {
    await latency();
    return clone(requireRun(ensure(), id));
  },

  runEvents: async (id: string): Promise<RunEvent[]> => {
    await latency();
    checkUuid(id);
    return clone(ensure().events[id] ?? []);
  },

  startRun: async (
    body: { agent: string; input: string; metadata?: Record<string, string>; maxTotalTokens?: number },
    idempotencyKey?: string,
  ): Promise<Run> => {
    await latency();
    if (idempotencyKey) {
      const existing = ensure().runs.find((r) => r.metadata?.['idempotency_key'] === idempotencyKey);
      if (existing) return clone(existing);
    }
    const errors: string[] = [];
    if (typeof body.agent !== 'string' || !AGENT_NAME.test(body.agent)) errors.push('agent must be a registry name such as "researcher"');
    if (typeof body.input !== 'string' || body.input.length < 1 || body.input.length > MAX_RUN_INPUT_CHARS) {
      errors.push(`input must be longer than or equal to 1 and shorter than or equal to ${MAX_RUN_INPUT_CHARS} characters`);
    }
    if (errors.length) throw new ApiError(errors.join(', '), 400);

    const s = ensure();
    const now = Date.now();
    const metadata = { ...(body.metadata ?? {}), ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}) };
    const run = newRun(uuid(), body.agent, body.input, Object.keys(metadata).length ? metadata : null, now);
    s.runs.push(run);
    s.events[run.id] = [];
    s.pending[run.id] = capPlan(startPlan(run, now), body.maxTotalTokens);
    if (s.pending[run.id]!.length === 0) {
      // Unknown agent: the runtime rejects StartRun before emitting anything, and the gateway
      // marks the run FAILED with the gRPC error message.
      const known = DEMO_AGENTS.map((a) => `'${a.name}'`).sort().join(', ');
      setTimeout(() => {
        update(run.id, { status: 'FAILED', error: `5 NOT_FOUND: unknown agent '${body.agent}'; known: [${known}]` });
        save();
      }, 300);
    }
    save();
    schedule();
    return clone(run);
  },

  approve: async (id: string, body: { approved: boolean; feedback?: string }): Promise<Run> => {
    await latency();
    const s = ensure();
    const run = requireRun(s, id);
    if (run.status !== 'WAITING_APPROVAL') throw new ApiError(`run ${id} is ${run.status}, not WAITING_APPROVAL`, 409);
    if (typeof body.approved !== 'boolean') throw new ApiError('approved must be a boolean value', 400);
    update(id, { status: 'RUNNING', interrupt: null });
    s.pending[id] = resumePlan(run, s.events[id] ?? [], { approved: body.approved, feedback: body.feedback ?? '' }, Date.now());
    save();
    schedule();
    return clone(run);
  },

  cancel: async (id: string, body: { reason?: string } = {}): Promise<Run> => {
    await latency();
    const s = ensure();
    const run = requireRun(s, id);
    if (TERMINAL_STATUSES.has(run.status)) return clone(run);
    const reason = body.reason ?? '';
    // The runtime drops whatever was still planned and emits one CANCELLED event.
    const wasWaiting = run.status === 'WAITING_APPROVAL';
    s.pending[id] = [{ at: Date.now() + 120, type: 'CANCELLED', node: '', payload: { reason, while: wasWaiting ? 'waiting_approval' : 'running' }, usage: cumulativeUsage(s.events[id] ?? []) }];
    save();
    schedule();
    return clone(run);
  },

  tools: async (): Promise<Tool[]> => {
    await latency();
    return clone(DEMO_TOOLS);
  },

  knowledgeStats: async (): Promise<KnowledgeStats> => {
    await latency();
    return demoKnowledgeStats();
  },

  searchKnowledge: async (body: { query: string; k?: number; minScore?: number }): Promise<SearchResult> => {
    await latency();
    return demoSearch(body);
  },

  ingestDocument: async (body: { title: string; text: string; source?: string }): Promise<IngestResult> => {
    await latency();
    return demoIngest(body);
  },
};

/** Simulate max_total_tokens: once the running total passes the cap, replace the rest with BUDGET_EXCEEDED. */
function capPlan(plan: Pending[], cap?: number): Pending[] {
  if (!cap || cap <= 0) return plan;
  let total = 0;
  const out: Pending[] = [];
  for (const p of plan) {
    out.push(p);
    if (p.type === 'TOKEN_USAGE' && p.usage) {
      total += p.usage.total_tokens;
      if (total > cap) {
        out.push({
          at: p.at + 20,
          type: 'BUDGET_EXCEEDED',
          node: '',
          payload: { error: `token budget exceeded: ${total} > ${cap}`, max_total_tokens: cap, total_tokens: total },
          usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: total },
        });
        return out;
      }
    }
  }
  return out;
}

/** Subscribe to every RunEvent the simulation emits. Used by the demo socket. */
export function onDemoEvent(fn: Listener): () => void {
  ensure();
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// ---------------------------------------------------------------------------- plans

function startPlan(run: Run, now: number): Pending[] {
  const plan = new Planner(now);
  let nodes: NodeResult[];
  let output: Record<string, unknown> | null = null;
  if (run.agent === 'researcher') ({ nodes, output } = researcherNodes(run.input));
  else if (run.agent === 'writer') ({ nodes, output } = writerNodes(run.input));
  else if (run.agent === 'reviewer') nodes = [];
  else if (run.agent === 'engineer') return engineerStartPlan(run, plan);
  else return [];

  plan.add(350, 'RUN_STARTED', '', { input: preview(run.input) });
  if (run.agent === 'reviewer') {
    const { node, review } = reviewerReview(run.input);
    plan.node(node);
    plan.add(140, 'NODE_STARTED', 'human_approval', {});
    // human_approval calls interrupt(): the node starts but never finishes until ResumeRun.
    plan.add(40, 'INTERRUPT', 'human_approval', {
      question: 'The reviewer recommends a verdict. Approve to publish, reject to send back.',
      review,
      submission_preview: run.input.slice(0, 400),
    });
    return plan.events;
  }
  for (const n of nodes) plan.node(n);
  plan.add(90, 'DONE', '', { output, status: 'COMPLETED' });
  return plan.events;
}

function resumePlan(run: Run, history: RunEvent[], decision: { approved: boolean; feedback: string }, now: number): Pending[] {
  const plan = new Planner(now);
  if (run.agent === 'engineer') return engineerResumePlan(run, decision, plan);
  const interrupt = [...history].reverse().find((e) => e.type === 'INTERRUPT');
  const review = (interrupt?.payload.review as Record<string, unknown> | undefined) ?? {};
  const output = {
    status: decision.approved ? 'approved' : 'rejected',
    review,
    feedback: decision.feedback,
    approved_by: 'dashboard',
  };
  plan.add(300, 'RESUMED', '', { ...decision });
  // LangGraph replays human_approval from the checkpoint; this time interrupt() returns the decision.
  plan.node({ node: 'human_approval', update: { approval: { ...decision } }, usage: null, durationMs: 3 });
  plan.node({ node: 'finalize', update: { output }, usage: null, durationMs: 1 });
  plan.add(80, 'DONE', '', { output, status: decision.approved ? 'COMPLETED' : 'REJECTED' });
  return plan.events;
}

// ---------------------------------------------------------------------------- engineer plans
// Mirror of agents/engineer.py: think -> act (tool calls) -> think ..., with the approval
// interrupt before any write executes, and TOOL_CALL / TOOL_RESULT events from tools/base.py.

function toolSummary(c: DemoToolCall): Record<string, unknown> {
  const preview = c.ok ? JSON.stringify(c.data) : c.error;
  return {
    tool: c.tool,
    ok: c.ok,
    duration_ms: c.durationMs,
    attempts: 1,
    deduplicated: false,
    error: c.error,
    preview: preview.length <= 300 ? preview : preview.slice(0, 297) + '...',
  };
}

function toolLogEntry(c: DemoToolCall): Record<string, unknown> {
  return { call_id: c.callId, args: c.args, ...toolSummary(c) };
}

/** One `act` node: the tool calls of a round, as the runtime emits them. */
function actRound(plan: Planner, calls: DemoToolCall[], approved: boolean | null, step: number, contextCount: number) {
  plan.add(20, 'NODE_STARTED', 'act', {});
  let ms = 0;
  for (const c of calls) {
    const sideEffect = c.tool === 'record_note';
    plan.add(5, 'TOOL_CALL', 'act', { tool: c.tool, call_id: c.callId, args: c.args, side_effect: sideEffect, approved: sideEffect ? approved : null });
    plan.add(c.durationMs, 'TOOL_RESULT', 'act', { call_id: c.callId, ...toolSummary(c) });
    ms += c.durationMs + 5;
  }
  plan.add(2, 'NODE_FINISHED', 'act', {
    duration_ms: Number((ms + 0.6).toFixed(1)),
    summary: { tool_log: `${calls.length} item(s)`, tool_steps: String(step), context: `${contextCount} item(s)` },
  });
}

function engineerOutput(e: EngineerData, decision: { approved: boolean; feedback: string } | null, steps: number): Record<string, unknown> {
  const log = e.readCalls.map(toolLogEntry);
  if (e.note && decision) {
    log.push(toolLogEntry(noteCall(e, decision)));
  }
  return {
    answer: e.answer(decision),
    tool_calls: log,
    sources: e.sources,
    tool_steps: steps,
    tool_steps_limit: TOOL_STEPS_LIMIT,
    final_answer_by_model: true,
  };
}

function noteCall(e: EngineerData, decision: { approved: boolean; feedback: string }): DemoToolCall {
  const note = e.note!;
  if (!decision.approved) {
    const feedback = decision.feedback.trim();
    return { callId: 'stub_record_note_3_0', tool: 'record_note', args: note, ok: false, data: {}, error: 'rejected by the human reviewer' + (feedback ? `: ${feedback}` : ''), durationMs: 0.1 };
  }
  return {
    callId: 'stub_record_note_3_0',
    tool: 'record_note',
    args: note,
    ok: true,
    data: { note_id: e.noteId, title: note.title, created: true, deduplicated: false, indexed: true, source: `note://${e.noteId}` },
    error: '',
    durationMs: 48,
  };
}

function engineerStartPlan(run: Run, plan: Planner): Pending[] {
  const e = engineerData(run.input);
  const contextCount = e.sources.length;
  plan.add(350, 'RUN_STARTED', '', { input: preview(run.input) });
  // Round 1: the model asks for the read-only tools; they run without approval.
  plan.node({ node: 'think', update: {}, usage: e.thinkUsage[0]!, durationMs: 1100 });
  actRound(plan, e.readCalls, null, 1, contextCount);
  if (e.note) {
    // Round 2: the model asks for record_note. act validates it and interrupts before running anything.
    plan.node({ node: 'think', update: {}, usage: e.thinkUsage[1]!, durationMs: 700 });
    plan.add(20, 'NODE_STARTED', 'act', {});
    plan.add(10, 'INTERRUPT', 'act', {
      kind: 'tool_approval',
      node: 'act',
      question: APPROVAL_QUESTION,
      tool_calls: [{ id: 'stub_record_note_3_0', name: 'record_note', args: e.note }],
    });
    return plan.events;
  }
  const output = engineerOutput(e, null, 1);
  plan.node({ node: 'think', update: { output }, usage: e.thinkUsage[2]!, durationMs: 900 });
  plan.add(90, 'DONE', '', { output, status: 'COMPLETED' });
  return plan.events;
}

function engineerResumePlan(run: Run, decision: { approved: boolean; feedback: string }, plan: Planner): Pending[] {
  const e = engineerData(run.input);
  plan.add(300, 'RESUMED', '', { ...decision });
  // LangGraph replays `act` from its first line; this time interrupt() returns the decision.
  actRound(plan, e.note ? [noteCall(e, decision)] : [], decision.approved, 2, e.sources.length);
  const output = engineerOutput(e, decision, 2);
  plan.node({ node: 'think', update: { output }, usage: e.thinkUsage[2]!, durationMs: 1300 });
  plan.add(80, 'DONE', '', { output, status: 'COMPLETED' });
  return plan.events;
}

/** Builds a timed event list, the way the runtime's @traced decorator emits node events. */
class Planner {
  readonly events: Pending[] = [];
  constructor(private t: number) {}

  add(afterMs: number, type: RunEventType, node: string, payload: Record<string, unknown>, usage: TokenUsage | null = null) {
    this.t += afterMs;
    this.events.push({ at: this.t, type, node, payload, usage });
  }

  node(n: NodeResult) {
    this.add(120, 'NODE_STARTED', n.node, {});
    const ms = n.durationMs + Math.random();
    this.add(Math.round(n.durationMs), 'NODE_FINISHED', n.node, { duration_ms: Number(ms.toFixed(1)), summary: summarizeUpdate(n.update) });
    if (n.usage) this.add(15, 'TOKEN_USAGE', n.node, {}, n.usage);
  }
}

// ---------------------------------------------------------------------------- event application

function emit(s: State, runId: string, p: Pending, at: number): RunEvent | null {
  const run = s.runs.find((r) => r.id === runId);
  if (!run) return null;
  const log = (s.events[runId] ??= []);
  const usage = p.type === 'DONE' ? cumulativeUsage(log) : p.usage;
  const event: RunEvent = {
    runId,
    agent: run.agent,
    type: p.type,
    node: p.node,
    seq: (log[log.length - 1]?.seq ?? 0) + 1,
    timestamp: new Date(at).toISOString(),
    payload: p.payload,
    usage,
    metadata: run.metadata ?? {},
  };
  log.push(event);
  applyStatus(run, event, at);
  return event;
}

/** Mirror of RunsService.applyStatus in the gateway. */
function applyStatus(run: Run, ev: RunEvent, at: number) {
  const touch = () => (run.updatedAt = new Date(at).toISOString());
  switch (ev.type) {
    case 'RUN_STARTED':
    case 'RESUMED':
      run.status = 'RUNNING';
      return touch();
    case 'INTERRUPT':
      run.status = 'WAITING_APPROVAL';
      run.interrupt = ev.payload;
      return touch();
    case 'DONE': {
      const output = (ev.payload.output as Record<string, unknown> | undefined) ?? {};
      run.status = ev.payload.status === 'REJECTED' || output.status === 'rejected' ? 'REJECTED' : 'COMPLETED';
      run.output = output;
      run.usage = ev.usage;
      run.interrupt = null;
      return touch();
    }
    case 'FAILED':
    case 'BUDGET_EXCEEDED':
      run.status = 'FAILED';
      run.error = String(ev.payload.error ?? 'unknown error');
      if (ev.usage) run.usage = ev.usage;
      return touch();
    case 'CANCELLED':
      run.status = 'CANCELLED';
      run.interrupt = null;
      run.error = typeof ev.payload.reason === 'string' && ev.payload.reason ? ev.payload.reason : null;
      if (ev.usage) run.usage = ev.usage;
      return touch();
  }
}

function cumulativeUsage(events: RunEvent[]): TokenUsage {
  const total: TokenUsage = { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 };
  for (const e of events) {
    if (e.type !== 'TOKEN_USAGE' || !e.usage) continue;
    total.prompt_tokens += e.usage.prompt_tokens;
    total.completion_tokens += e.usage.completion_tokens;
    total.total_tokens += e.usage.total_tokens;
  }
  return total;
}

/** Emit everything that is due, then sleep until the next pending event. */
function pump() {
  timer = null;
  const s = ensure();
  const now = Date.now();
  const due: { runId: string; p: Pending }[] = [];
  for (const [runId, list] of Object.entries(s.pending)) {
    while (list.length && list[0]!.at <= now) due.push({ runId, p: list.shift()! });
    if (!list.length) delete s.pending[runId];
  }
  if (due.length) {
    due.sort((a, b) => a.p.at - b.p.at);
    const emitted = due.map(({ runId, p }) => emit(s, runId, p, p.at)).filter((e): e is RunEvent => e !== null);
    save();
    for (const ev of emitted) for (const fn of listeners) fn(clone(ev));
  }
  schedule();
}

function schedule() {
  if (!isBrowser || timer) return;
  const next = Math.min(...Object.values(ensure().pending).map((l) => l[0]?.at ?? Infinity));
  if (next === Infinity) return;
  timer = setTimeout(pump, Math.max(0, next - Date.now()));
}

// ---------------------------------------------------------------------------- state

function ensure(): State {
  if (state) return state;
  state = (isBrowser && load()) || seed(Date.now());
  if (isBrowser) {
    save();
    schedule();
  }
  return state;
}

function load(): State | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as State;
    return parsed && parsed.v === 1 && Array.isArray(parsed.runs) ? parsed : null;
  } catch {
    return null;
  }
}

function save() {
  if (!isBrowser || !state) return;
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // storage blocked or full: the demo keeps working in memory for this page view
  }
}

/** A small history so the first visit is not empty: three finished runs and one waiting on you. */
function seed(now: number): State {
  const s: State = { v: 1, runs: [], events: {}, pending: {} };
  const MIN = 60_000;
  const replay = (id: string, agent: string, input: string, startedAgo: number, decision?: { approved: boolean; feedback: string; after: number }) => {
    const t0 = now - startedAgo;
    const run = newRun(id, agent, input, { source: 'seed' }, t0);
    s.runs.push(run);
    s.events[id] = [];
    for (const p of startPlan(run, t0)) emit(s, id, p, p.at);
    if (decision) {
      run.status = 'RUNNING';
      run.interrupt = null;
      for (const p of resumePlan(run, s.events[id] ?? [], decision, t0 + decision.after)) emit(s, id, p, p.at);
    }
  };
  replay('3f6b1c52-8e2a-4d71-9b0c-5a7e2f4d8c13', 'researcher', SEED_INPUTS.researcher, 128 * MIN);
  replay('a2d94e07-6c1b-4f38-8e55-0b9c3d7a1f62', 'writer', SEED_INPUTS.writer, 74 * MIN);
  replay('c81e5f3a-0d47-4b9e-a6c2-7f1d8e3b9a40', 'reviewer', SEED_INPUTS.reviewerApproved, 41 * MIN, {
    approved: true,
    feedback: 'Numbers checked against the load test. Ship it.',
    after: 3 * MIN,
  });
  replay('5be7a9d1-2f83-4c06-b1e4-9d0a6c5f7e28', 'reviewer', SEED_INPUTS.reviewerWaiting, 6 * MIN);
  replay('7d2c4e91-5b3a-4f08-9c6d-1e8f3a7b2c54', 'engineer', SEED_INPUTS.engineer, 22 * MIN, {
    approved: true,
    feedback: 'Value matches the hand calculation.',
    after: 2 * MIN,
  });
  return s;
}

function newRun(id: string, agent: string, input: string, metadata: Record<string, string> | null, at: number): Run {
  const iso = new Date(at).toISOString();
  return { id, agent, input, status: 'QUEUED', metadata, output: null, interrupt: null, usage: null, error: null, createdAt: iso, updatedAt: iso };
}

function update(id: string, patch: Partial<Run> & { status?: RunStatus }) {
  const run = ensure().runs.find((r) => r.id === id);
  if (run) Object.assign(run, patch, { updatedAt: new Date().toISOString() });
}

function requireRun(s: State, id: string): Run {
  checkUuid(id);
  const run = s.runs.find((r) => r.id === id);
  if (!run) throw new ApiError(`run ${id} not found`, 404);
  return run;
}

function checkUuid(id: string) {
  if (!UUID.test(id)) throw new ApiError('Validation failed (uuid is expected)', 400);
}

// ---------------------------------------------------------------------------- utils

function preview(text: string): string {
  return text.length <= 200 ? text : text.slice(0, 197) + '...';
}

function uuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/** A short, jittery delay so the UI behaves like it is talking to a server. */
function latency(): Promise<void> {
  return isBrowser ? new Promise((r) => setTimeout(r, 60 + Math.random() * 120)) : Promise.resolve();
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}
