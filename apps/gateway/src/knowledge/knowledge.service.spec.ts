import { BadRequestException, PayloadTooLargeException, ServiceUnavailableException } from '@nestjs/common';
import { status as GrpcStatus } from '@grpc/grpc-js';
import { Test } from '@nestjs/testing';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { AgentGrpcClient } from '../grpc/agent-grpc.client';
import { StartRunDto } from '../runs/dto/start-run.dto';
import { IngestDocumentDto, MAX_DOCUMENT_CHARS } from './dto/ingest-document.dto';
import { SearchKnowledgeDto } from './dto/search-knowledge.dto';
import { KnowledgeService } from './knowledge.service';

const grpcError = (code: number, details: string) => Object.assign(new Error(`${code}: ${details}`), { code, details });

describe('KnowledgeService', () => {
  let service: KnowledgeService;
  let grpc: { ingestDocument: jest.Mock; searchKnowledge: jest.Mock; getKnowledgeStats: jest.Mock; listTools: jest.Mock };

  beforeEach(async () => {
    grpc = { ingestDocument: jest.fn(), searchKnowledge: jest.fn(), getKnowledgeStats: jest.fn(), listTools: jest.fn() };
    const moduleRef = await Test.createTestingModule({
      providers: [KnowledgeService, { provide: AgentGrpcClient, useValue: grpc }],
    }).compile();
    service = moduleRef.get(KnowledgeService);
  });

  it('ingests a document and maps the result to camelCase', async () => {
    grpc.ingestDocument.mockResolvedValue({ source: 'docs/a.md', title: 'A', outcome: 'inserted', chunks: 3, chars: 1200, doc_hash: 'abc' });
    const result = await service.ingest({ title: 'A', text: 'body', source: 'docs/a.md' });
    expect(grpc.ingestDocument).toHaveBeenCalledWith({ title: 'A', source: 'docs/a.md', text: 'body' });
    expect(result).toEqual({ source: 'docs/a.md', title: 'A', outcome: 'inserted', chunks: 3, chars: 1200, docHash: 'abc' });
  });

  it('searches with the runtime floor unless the caller sets one', async () => {
    grpc.searchKnowledge.mockResolvedValue({
      hits: [{ id: '1', content: 'c', score: 0.81, title: 'T', source: 'docs/a.md', heading: 'H', chunk_index: 2, metadata_json: '{}' }],
      min_score: 0.55,
      embedding_model: 'fastembed:BAAI/bge-small-en-v1.5',
      duration_ms: 12.5,
    });
    const result = await service.search({ query: 'how' });
    expect(grpc.searchKnowledge).toHaveBeenCalledWith({ query: 'how', k: 0, min_score: 0, has_min_score: false });
    expect(result.hits[0]).toEqual({ id: '1', content: 'c', score: 0.81, title: 'T', source: 'docs/a.md', heading: 'H', chunkIndex: 2 });
    expect(result.minScore).toBe(0.55);

    await service.search({ query: 'how', k: 3, minScore: 0 });
    expect(grpc.searchKnowledge).toHaveBeenLastCalledWith({ query: 'how', k: 3, min_score: 0, has_min_score: true });
  });

  it('returns stats with the limits parsed', async () => {
    grpc.getKnowledgeStats.mockResolvedValue({
      namespace: 'knowledge',
      documents: 19,
      chunks: 175,
      embedding_model: 'm',
      embedding_dim: 384,
      min_score: 0.55,
      store: 'PgVectorMemory',
      limits_json: '{"max_document_chars":50000,"run_max_input_chars":8000}',
    });
    const stats = await service.stats();
    expect(stats.limits).toEqual({ max_document_chars: 50000, run_max_input_chars: 8000 });
    expect(stats.embeddingDim).toBe(384);
  });

  it('lists tools with their side-effect and approval flags', async () => {
    grpc.listTools.mockResolvedValue([
      { name: 'record_note', description: 'd', side_effect: true, requires_approval: true, parameters_json: '{"type":"object"}' },
    ]);
    expect(await service.tools()).toEqual([
      { name: 'record_note', description: 'd', sideEffect: true, requiresApproval: true, parameters: { type: 'object' } },
    ]);
  });

  it('maps runtime limit errors to 413, bad input to 400 and anything else to 503', async () => {
    grpc.ingestDocument.mockRejectedValue(grpcError(GrpcStatus.RESOURCE_EXHAUSTED, 'document is 60000 characters; the limit is 50000'));
    await expect(service.ingest({ title: 'A', text: 'x' })).rejects.toBeInstanceOf(PayloadTooLargeException);
    await expect(service.ingest({ title: 'A', text: 'x' })).rejects.toThrow('the limit is 50000');

    grpc.searchKnowledge.mockRejectedValue(grpcError(GrpcStatus.INVALID_ARGUMENT, 'query is required'));
    await expect(service.search({ query: ' ' })).rejects.toBeInstanceOf(BadRequestException);

    grpc.getKnowledgeStats.mockRejectedValue(grpcError(GrpcStatus.UNAVAILABLE, 'connection refused'));
    await expect(service.stats()).rejects.toBeInstanceOf(ServiceUnavailableException);
  });
});

describe('input limits (DTO validation)', () => {
  const errorsFor = async <T extends object>(cls: new () => T, body: Record<string, unknown>) =>
    (await validate(plainToInstance(cls, body))).map((e) => e.property);

  it('caps the run input at 8000 characters', async () => {
    expect(await errorsFor(StartRunDto, { agent: 'engineer', input: 'x'.repeat(8000) })).toEqual([]);
    expect(await errorsFor(StartRunDto, { agent: 'engineer', input: 'x'.repeat(8001) })).toEqual(['input']);
  });

  it('caps an ingested document and its title', async () => {
    expect(await errorsFor(IngestDocumentDto, { title: 'T', text: 'x'.repeat(MAX_DOCUMENT_CHARS) })).toEqual([]);
    expect(await errorsFor(IngestDocumentDto, { title: 'T', text: 'x'.repeat(MAX_DOCUMENT_CHARS + 1) })).toEqual(['text']);
    expect(await errorsFor(IngestDocumentDto, { title: 't'.repeat(201), text: 'x' })).toEqual(['title']);
    expect(await errorsFor(IngestDocumentDto, { title: 'T', text: '' })).toEqual(['text']);
  });

  it('caps a search query, k and the floor', async () => {
    expect(await errorsFor(SearchKnowledgeDto, { query: 'q'.repeat(500), k: 10, minScore: 0.5 })).toEqual([]);
    expect(await errorsFor(SearchKnowledgeDto, { query: 'q'.repeat(501) })).toEqual(['query']);
    expect(await errorsFor(SearchKnowledgeDto, { query: 'q', k: 11 })).toEqual(['k']);
    expect(await errorsFor(SearchKnowledgeDto, { query: 'q', minScore: 2 })).toEqual(['minScore']);
  });
});
