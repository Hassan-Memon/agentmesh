// Knowledge base and tool catalogue: thin translation between REST and the runtime's gRPC.
// Chunking, embedding, limits and the relevance floor all live in the runtime; this layer
// maps shapes (snake_case to camelCase) and gRPC status codes to HTTP status codes.
import {
  BadRequestException,
  HttpException,
  Injectable,
  PayloadTooLargeException,
  ServiceUnavailableException,
} from '@nestjs/common';
import { status as GrpcStatus } from '@grpc/grpc-js';
import { AgentGrpcClient } from '../grpc/agent-grpc.client';
import { IngestDocumentDto } from './dto/ingest-document.dto';
import { SearchKnowledgeDto } from './dto/search-knowledge.dto';

export interface IngestResultDto {
  source: string;
  title: string;
  /** inserted: new document. replaced: content changed. unchanged: same content, nothing done. */
  outcome: 'inserted' | 'replaced' | 'unchanged';
  chunks: number;
  chars: number;
  docHash: string;
}

export interface KnowledgeHitDto {
  id: string;
  content: string;
  score: number;
  title: string;
  source: string;
  heading: string;
  chunkIndex: number;
}

export interface SearchResultDto {
  hits: KnowledgeHitDto[];
  /** The relevance floor that was applied; hits under it were dropped. */
  minScore: number;
  embeddingModel: string;
  durationMs: number;
}

export interface KnowledgeStatsDto {
  namespace: string;
  documents: number;
  chunks: number;
  embeddingModel: string;
  embeddingDim: number;
  minScore: number;
  store: string;
  limits: Record<string, number>;
}

export interface ToolDto {
  name: string;
  description: string;
  sideEffect: boolean;
  requiresApproval: boolean;
  parameters: Record<string, unknown>;
}

/** gRPC errors carry a numeric `code`; turn the ones a caller can act on into HTTP errors. */
export function toHttpError(err: unknown): HttpException {
  const e = err as { code?: number; details?: string; message?: string };
  const detail = e.details || e.message || 'runtime error';
  switch (e.code) {
    case GrpcStatus.INVALID_ARGUMENT:
      return new BadRequestException(detail);
    case GrpcStatus.RESOURCE_EXHAUSTED:
      return new PayloadTooLargeException(detail);
    default:
      return new ServiceUnavailableException(`agent runtime unavailable: ${detail}`);
  }
}

function parseObject<T extends Record<string, unknown>>(json: string | undefined): T {
  try {
    const value: unknown = JSON.parse(json || '{}');
    return (value && typeof value === 'object' ? value : {}) as T;
  } catch {
    return {} as T;
  }
}

@Injectable()
export class KnowledgeService {
  constructor(private readonly grpc: AgentGrpcClient) {}

  async ingest(dto: IngestDocumentDto): Promise<IngestResultDto> {
    try {
      const res = await this.grpc.ingestDocument({ title: dto.title, source: dto.source ?? '', text: dto.text });
      return {
        source: res.source,
        title: res.title,
        outcome: res.outcome as IngestResultDto['outcome'],
        chunks: res.chunks,
        chars: res.chars,
        docHash: res.doc_hash,
      };
    } catch (err) {
      throw toHttpError(err);
    }
  }

  async search(dto: SearchKnowledgeDto): Promise<SearchResultDto> {
    try {
      const res = await this.grpc.searchKnowledge({
        query: dto.query,
        k: dto.k ?? 0,
        min_score: dto.minScore ?? 0,
        has_min_score: dto.minScore !== undefined,
      });
      return {
        hits: (res.hits ?? []).map((h) => ({
          id: h.id,
          content: h.content,
          score: h.score,
          title: h.title,
          source: h.source,
          heading: h.heading,
          chunkIndex: h.chunk_index,
        })),
        minScore: res.min_score,
        embeddingModel: res.embedding_model,
        durationMs: res.duration_ms,
      };
    } catch (err) {
      throw toHttpError(err);
    }
  }

  async stats(): Promise<KnowledgeStatsDto> {
    try {
      const res = await this.grpc.getKnowledgeStats({});
      return {
        namespace: res.namespace,
        documents: res.documents,
        chunks: res.chunks,
        embeddingModel: res.embedding_model,
        embeddingDim: res.embedding_dim,
        minScore: res.min_score,
        store: res.store,
        limits: parseObject<Record<string, number>>(res.limits_json),
      };
    } catch (err) {
      throw toHttpError(err);
    }
  }

  async tools(): Promise<ToolDto[]> {
    try {
      const tools = await this.grpc.listTools();
      return tools.map((t) => ({
        name: t.name,
        description: t.description,
        sideEffect: Boolean(t.side_effect),
        requiresApproval: Boolean(t.requires_approval),
        parameters: parseObject(t.parameters_json),
      }));
    } catch (err) {
      throw toHttpError(err);
    }
  }
}
