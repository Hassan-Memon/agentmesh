// Unit tests for the service layer with every I/O dependency mocked: gRPC client, Prisma,
// event log, WebSocket gateway. Nest's testing module builds the same DI graph as production.
import { ConflictException, NotFoundException } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { Prisma, RunStatus } from '@prisma/client';
import { BusState } from '../bus/bus-state';
import { EventLogService } from '../events/event-log.service';
import { AgentGrpcClient } from '../grpc/agent-grpc.client';
import type { GrpcRunEvent } from '../grpc/types';
import { PrismaService } from '../prisma/prisma.service';
import { RunsGateway } from '../ws/runs.gateway';
import { RunsService } from './runs.service';

async function* stream(events: GrpcRunEvent[]): AsyncIterable<GrpcRunEvent> {
  for (const e of events) yield e;
}

function ev(partial: Partial<GrpcRunEvent> & Pick<GrpcRunEvent, 'type' | 'seq'>): GrpcRunEvent {
  return {
    run_id: 'r1',
    agent: 'reviewer',
    node: '',
    timestamp: '2026-01-01T00:00:00Z',
    payload_json: '{}',
    usage: null,
    metadata: {},
    ...partial,
  };
}

describe('RunsService', () => {
  let service: RunsService;
  let prisma: { run: { create: jest.Mock; update: jest.Mock; findUnique: jest.Mock; findMany: jest.Mock } };
  let grpc: { startRun: jest.Mock; resumeRun: jest.Mock; cancelRun: jest.Mock };
  let events: { append: jest.Mock; list: jest.Mock; lastSeq: jest.Mock };
  let ws: { emitRunEvent: jest.Mock };
  let bus: BusState;

  beforeEach(async () => {
    prisma = {
      run: {
        create: jest.fn(async ({ data }) => ({ ...data, createdAt: new Date(), updatedAt: new Date() })),
        update: jest.fn(async ({ where, data }) => ({ id: where.id, ...data })),
        findUnique: jest.fn(),
        findMany: jest.fn(async () => []),
      },
    };
    grpc = { startRun: jest.fn(), resumeRun: jest.fn(), cancelRun: jest.fn(async () => ({ status: 'RUN_STATUS_CANCELLED' })) };
    events = { append: jest.fn(async () => undefined), list: jest.fn(async () => []), lastSeq: jest.fn(async () => 0) };
    ws = { emitRunEvent: jest.fn() };
    bus = new BusState();

    const moduleRef = await Test.createTestingModule({
      providers: [
        RunsService,
        { provide: PrismaService, useValue: prisma },
        { provide: AgentGrpcClient, useValue: grpc },
        { provide: EventLogService, useValue: events },
        { provide: RunsGateway, useValue: ws },
        { provide: BusState, useValue: bus },
      ],
    }).compile();

    service = moduleRef.get(RunsService);
  });

  it('creates a QUEUED run and streams it to COMPLETED', async () => {
    grpc.startRun.mockReturnValue(
      stream([
        ev({ type: 'RUN_STARTED', seq: 1 }),
        ev({ type: 'NODE_STARTED', seq: 2, node: 'outline' }),
        ev({
          type: 'DONE',
          seq: 3,
          payload_json: JSON.stringify({ status: 'COMPLETED', output: { draft: 'hello' } }),
          usage: { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 },
        }),
      ]),
    );

    const run = await service.start({ agent: 'writer', input: 'Write about gRPC' });
    expect(run.status).toBe(RunStatus.QUEUED);
    expect(grpc.startRun).toHaveBeenCalledWith(
      expect.objectContaining({ run_id: run.id, agent: 'writer', input: 'Write about gRPC' }),
    );

    await service.drain();

    expect(events.append).toHaveBeenCalledTimes(3);
    const statuses = prisma.run.update.mock.calls.map((c) => c[0].data.status);
    expect(statuses).toEqual([RunStatus.RUNNING, RunStatus.COMPLETED]);
    const done = prisma.run.update.mock.calls.at(-1)?.[0].data;
    expect(done.output).toEqual({ draft: 'hello' });
    expect(done.usage).toEqual({ prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 });
    // bus relay off => the service itself pushes to WebSocket clients
    expect(ws.emitRunEvent).toHaveBeenCalledTimes(3);
    expect(ws.emitRunEvent.mock.calls[2][0]).toMatchObject({ type: 'DONE', seq: 3, payload: { output: { draft: 'hello' } } });
  });

  it('marks the run WAITING_APPROVAL on INTERRUPT and stores the prompt', async () => {
    grpc.startRun.mockReturnValue(
      stream([
        ev({ type: 'RUN_STARTED', seq: 1 }),
        ev({ type: 'INTERRUPT', seq: 2, node: 'human_approval', payload_json: '{"question":"Approve?"}' }),
      ]),
    );
    await service.start({ agent: 'reviewer', input: 'Review me' });
    await service.drain();

    const last = prisma.run.update.mock.calls.at(-1)?.[0].data;
    expect(last.status).toBe(RunStatus.WAITING_APPROVAL);
    expect(last.interrupt).toEqual({ question: 'Approve?' });
  });

  it('does not emit to WebSocket when the bus relay is active', async () => {
    bus.relayEnabled = true;
    grpc.startRun.mockReturnValue(stream([ev({ type: 'RUN_STARTED', seq: 1 })]));
    await service.start({ agent: 'writer', input: 'x' });
    await service.drain();
    expect(ws.emitRunEvent).not.toHaveBeenCalled();
    expect(events.append).toHaveBeenCalledTimes(1);
  });

  it('approve resumes a WAITING_APPROVAL run and ends REJECTED when the human rejects', async () => {
    prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.WAITING_APPROVAL });
    grpc.resumeRun.mockReturnValue(
      stream([
        ev({ type: 'RESUMED', seq: 5 }),
        ev({ type: 'DONE', seq: 6, payload_json: JSON.stringify({ status: 'REJECTED', output: { status: 'rejected' } }) }),
      ]),
    );

    const run = await service.approve('r1', { approved: false, feedback: 'needs work' });
    expect(run.status).toBe(RunStatus.RUNNING);
    expect(grpc.resumeRun).toHaveBeenCalledWith({
      run_id: 'r1',
      approved: false,
      feedback: 'needs work',
      resume_payload_json: '',
      last_seq: 0,
    });
    await service.drain();
    expect(prisma.run.update.mock.calls.at(-1)?.[0].data.status).toBe(RunStatus.REJECTED);
  });

  it('approve refuses runs that are not waiting', async () => {
    prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.RUNNING });
    await expect(service.approve('r1', { approved: true })).rejects.toBeInstanceOf(ConflictException);
    expect(grpc.resumeRun).not.toHaveBeenCalled();
  });

  it('get throws NotFound for unknown ids', async () => {
    prisma.run.findUnique.mockResolvedValue(null);
    await expect(service.get('missing')).rejects.toBeInstanceOf(NotFoundException);
  });

  it('a failing stream marks the run FAILED with the error message', async () => {
    const failing: AsyncIterable<GrpcRunEvent> = {
      [Symbol.asyncIterator]: () => ({
        next: () => Promise.reject(new Error('14 UNAVAILABLE: runtime down')),
      }),
    };
    grpc.startRun.mockReturnValue(failing);
    await service.start({ agent: 'writer', input: 'x' });
    await service.drain();
    const last = prisma.run.update.mock.calls.at(-1)?.[0].data;
    expect(last.status).toBe(RunStatus.FAILED);
    expect(last.error).toContain('UNAVAILABLE');
  });

  it('approve passes the last persisted seq so a restarted runtime keeps numbering', async () => {
    prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.WAITING_APPROVAL });
    events.lastSeq.mockResolvedValue(6);
    grpc.resumeRun.mockReturnValue(stream([ev({ type: 'RESUMED', seq: 7 })]));
    await service.approve('r1', { approved: true });
    expect(events.lastSeq).toHaveBeenCalledWith('r1');
    expect(grpc.resumeRun).toHaveBeenCalledWith(expect.objectContaining({ last_seq: 6 }));
  });

  it('start passes maxTotalTokens through to the runtime', async () => {
    grpc.startRun.mockReturnValue(stream([]));
    await service.start({ agent: 'writer', input: 'x', maxTotalTokens: 500 });
    expect(grpc.startRun).toHaveBeenCalledWith(expect.objectContaining({ max_total_tokens: 500 }));
  });

  it('start passes maxCostUsd through to the runtime', async () => {
    grpc.startRun.mockReturnValue(stream([]));
    await service.start({ agent: 'lead', input: 'x', maxCostUsd: 0.25 });
    expect(grpc.startRun).toHaveBeenCalledWith(expect.objectContaining({ max_cost_usd: 0.25 }));
  });

  it('continue resumes a stopped run from its checkpoint with new caps', async () => {
    prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.FAILED });
    events.lastSeq.mockResolvedValue(9);
    grpc.resumeRun.mockReturnValue(stream([ev({ type: 'RESUMED', seq: 10 })]));
    const run = await service.continue('r1', { maxCostUsd: 2 });
    expect(run.status).toBe(RunStatus.RUNNING);
    const request = grpc.resumeRun.mock.calls[0][0];
    expect(request.last_seq).toBe(9);
    expect(JSON.parse(request.resume_payload_json)).toEqual({ mode: 'continue', max_cost_usd: 2 });
  });

  it('continue refuses runs that are not FAILED or CANCELLED', async () => {
    prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.COMPLETED });
    await expect(service.continue('r1')).rejects.toBeInstanceOf(ConflictException);
  });

  it('BUDGET_EXCEEDED marks the run FAILED with the error and usage', async () => {
    grpc.startRun.mockReturnValue(
      stream([
        ev({ type: 'RUN_STARTED', seq: 1 }),
        ev({
          type: 'BUDGET_EXCEEDED',
          seq: 2,
          payload_json: JSON.stringify({ error: 'token budget exceeded: 120 > 100', max_total_tokens: 100, total_tokens: 120 }),
          usage: { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 },
        }),
      ]),
    );
    await service.start({ agent: 'writer', input: 'x', maxTotalTokens: 100 });
    await service.drain();
    const last = prisma.run.update.mock.calls.at(-1)?.[0].data;
    expect(last.status).toBe(RunStatus.FAILED);
    expect(last.error).toContain('token budget exceeded');
    expect(last.usage).toEqual({ prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 });
  });

  describe('idempotency', () => {
    it('returns the existing run for a repeated Idempotency-Key without calling the runtime', async () => {
      const existing = { id: 'first', status: RunStatus.RUNNING, idempotencyKey: 'k1' };
      prisma.run.findUnique.mockResolvedValue(existing);
      const run = await service.start({ agent: 'writer', input: 'x' }, 'k1');
      expect(run).toBe(existing);
      expect(prisma.run.create).not.toHaveBeenCalled();
      expect(grpc.startRun).not.toHaveBeenCalled();
    });

    it('stores the key on first use', async () => {
      prisma.run.findUnique.mockResolvedValue(null);
      grpc.startRun.mockReturnValue(stream([]));
      await service.start({ agent: 'writer', input: 'x' }, 'k2');
      expect(prisma.run.create.mock.calls[0][0].data.idempotencyKey).toBe('k2');
    });

    it('a lost race on the unique index returns the winner', async () => {
      prisma.run.findUnique.mockResolvedValueOnce(null).mockResolvedValueOnce({ id: 'winner', idempotencyKey: 'k3' });
      prisma.run.create.mockRejectedValueOnce(
        new Prisma.PrismaClientKnownRequestError('unique', { code: 'P2002', clientVersion: 'test' }),
      );
      const run = await service.start({ agent: 'writer', input: 'x' }, 'k3');
      expect(run.id).toBe('winner');
      expect(grpc.startRun).not.toHaveBeenCalled();
    });

    it('without a key every call starts a new run', async () => {
      grpc.startRun.mockReturnValue(stream([]));
      await service.start({ agent: 'writer', input: 'x' });
      await service.start({ agent: 'writer', input: 'x' });
      expect(prisma.run.create).toHaveBeenCalledTimes(2);
      expect(prisma.run.create.mock.calls[0][0].data.idempotencyKey).toBeNull();
    });
  });

  describe('cancel', () => {
    it('a WAITING_APPROVAL run is told to the runtime and marked CANCELLED here', async () => {
      prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.WAITING_APPROVAL });
      const run = await service.cancel('r1', { reason: 'no longer needed' });
      expect(grpc.cancelRun).toHaveBeenCalledWith({ run_id: 'r1', reason: 'no longer needed' });
      expect(run.status).toBe(RunStatus.CANCELLED);
      expect(prisma.run.update.mock.calls.at(-1)?.[0].data.error).toBe('no longer needed');
    });

    it('a RUNNING run is cancelled through the open stream, which persists CANCELLED', async () => {
      let release!: () => void;
      const gate = new Promise<void>((r) => (release = r));
      async function* slow(): AsyncIterable<GrpcRunEvent> {
        yield ev({ type: 'RUN_STARTED', seq: 1 });
        await gate;
        yield ev({ type: 'CANCELLED', seq: 2, payload_json: JSON.stringify({ reason: 'stop', while: 'running' }) });
      }
      grpc.startRun.mockReturnValue(slow());
      const started = await service.start({ agent: 'writer', input: 'x' });
      prisma.run.findUnique.mockResolvedValue({ id: started.id, status: RunStatus.RUNNING });

      const run = await service.cancel(started.id, { reason: 'stop' });
      expect(grpc.cancelRun).toHaveBeenCalledWith({ run_id: started.id, reason: 'stop' });
      expect(run.status).toBe(RunStatus.RUNNING); // not yet: the runtime decides when it has stopped

      release();
      await service.drain();
      const last = prisma.run.update.mock.calls.at(-1)?.[0].data;
      expect(last.status).toBe(RunStatus.CANCELLED);
      expect(last.error).toBe('stop');
    });

    it('is a no-op on terminal runs', async () => {
      prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.COMPLETED });
      const run = await service.cancel('r1');
      expect(run.status).toBe(RunStatus.COMPLETED);
      expect(grpc.cancelRun).not.toHaveBeenCalled();
    });

    it('still cancels locally when the runtime has no record (NOT_FOUND)', async () => {
      prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.WAITING_APPROVAL });
      grpc.cancelRun.mockRejectedValueOnce(new Error("5 NOT_FOUND: unknown run 'r1'"));
      const run = await service.cancel('r1');
      expect(run.status).toBe(RunStatus.CANCELLED);
    });

    it('propagates other runtime errors', async () => {
      prisma.run.findUnique.mockResolvedValue({ id: 'r1', status: RunStatus.RUNNING });
      grpc.cancelRun.mockRejectedValueOnce(new Error('14 UNAVAILABLE'));
      await expect(service.cancel('r1')).rejects.toThrow('UNAVAILABLE');
    });
  });
});
