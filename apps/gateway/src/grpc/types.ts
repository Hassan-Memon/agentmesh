// Hand-written TypeScript mirrors of proto/agentmesh/v1/agent.proto.
//
// We load the .proto at runtime with @grpc/proto-loader (no codegen step), so these
// interfaces are what gives us compile-time safety. Field names are snake_case because the
// loader is configured with `keepCase: true` to match the JSON the Python side publishes
// on the bus. Enums are loaded as strings (`enums: String`).

import type { ClientReadableStream, ServiceError } from '@grpc/grpc-js';

export type RunEventType =
  | 'RUN_EVENT_TYPE_UNSPECIFIED'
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

export type GrpcRunStatus =
  | 'RUN_STATUS_UNSPECIFIED'
  | 'RUN_STATUS_QUEUED'
  | 'RUN_STATUS_RUNNING'
  | 'RUN_STATUS_WAITING_APPROVAL'
  | 'RUN_STATUS_COMPLETED'
  | 'RUN_STATUS_FAILED'
  | 'RUN_STATUS_REJECTED'
  | 'RUN_STATUS_CANCELLED';

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface AgentInfo {
  name: string;
  description: string;
  version: string;
  capabilities: string[];
  requires_approval: boolean;
}

export interface ListAgentsResponse {
  agents: AgentInfo[];
}

export interface StartRunRequest {
  run_id: string;
  agent: string;
  input: string;
  metadata?: Record<string, string>;
  /** Hard cap on total tokens for the run; 0 = runtime default. */
  max_total_tokens?: number;
  /** Hard cap on model spend in USD for the run; 0 = runtime default. */
  max_cost_usd?: number;
}

export interface ResumeRunRequest {
  run_id: string;
  approved: boolean;
  feedback?: string;
  resume_payload_json?: string;
  /** Highest seq already persisted, so a restarted runtime keeps numbering. */
  last_seq?: number;
}

export interface GetRunRequest {
  run_id: string;
}

export interface CancelRunRequest {
  run_id: string;
  reason?: string;
}

export interface GetRunResponse {
  run_id: string;
  agent: string;
  status: GrpcRunStatus;
  output_json: string;
  interrupt_json: string;
  usage?: TokenUsage;
  error: string;
}

export interface GrpcRunEvent {
  run_id: string;
  agent: string;
  type: RunEventType;
  node: string;
  seq: number;
  timestamp: string;
  payload_json: string;
  usage?: TokenUsage | null;
  metadata?: Record<string, string>;
}

export interface ToolInfo {
  name: string;
  description: string;
  side_effect: boolean;
  requires_approval: boolean;
  parameters_json: string;
}

export interface ListToolsResponse {
  tools: ToolInfo[];
}

export interface IngestDocumentRequest {
  title: string;
  source?: string;
  text: string;
  namespace?: string;
}

export interface IngestDocumentResponse {
  source: string;
  title: string;
  outcome: string;
  chunks: number;
  chars: number;
  doc_hash: string;
}

export interface SearchKnowledgeRequest {
  query: string;
  k?: number;
  min_score?: number;
  has_min_score?: boolean;
  namespace?: string;
}

export interface KnowledgeHit {
  id: string;
  content: string;
  score: number;
  title: string;
  source: string;
  heading: string;
  chunk_index: number;
  metadata_json: string;
}

export interface SearchKnowledgeResponse {
  hits: KnowledgeHit[];
  min_score: number;
  embedding_model: string;
  duration_ms: number;
}

export interface GetKnowledgeStatsResponse {
  namespace: string;
  documents: number;
  chunks: number;
  embedding_model: string;
  embedding_dim: number;
  min_score: number;
  store: string;
  limits_json: string;
}

type UnaryCallback<T> = (err: ServiceError | null, response: T) => void;

/** The shape proto-loader gives us for `agentmesh.v1.AgentService`. */
export interface AgentServiceClient {
  ListAgents(request: Record<string, never>, callback: UnaryCallback<ListAgentsResponse>): void;
  StartRun(request: StartRunRequest): ClientReadableStream<GrpcRunEvent>;
  ResumeRun(request: ResumeRunRequest): ClientReadableStream<GrpcRunEvent>;
  GetRun(request: GetRunRequest, callback: UnaryCallback<GetRunResponse>): void;
  CancelRun(request: CancelRunRequest, callback: UnaryCallback<GetRunResponse>): void;
  ListTools(request: Record<string, never>, callback: UnaryCallback<ListToolsResponse>): void;
  IngestDocument(request: IngestDocumentRequest, callback: UnaryCallback<IngestDocumentResponse>): void;
  SearchKnowledge(request: SearchKnowledgeRequest, callback: UnaryCallback<SearchKnowledgeResponse>): void;
  GetKnowledgeStats(request: { namespace?: string }, callback: UnaryCallback<GetKnowledgeStatsResponse>): void;
  waitForReady(deadline: Date | number, callback: (error?: Error) => void): void;
  close(): void;
}
