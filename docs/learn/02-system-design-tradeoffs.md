# 02. System design trade-offs

This is the "what happens at 10x" lesson. For each concern: what the MVP does, what breaks
first, and the next step. Numbers are rough but realistic for the free-tier deploy.

## Scaling

**Gateway.** Stateless apart from WebSocket connections. Horizontal scaling works today
because the RabbitMQ relay (`bus/rabbitmq-consumer.service.ts`) gives every replica every
event, so each replica can serve its own clients. Around 10k sockets per instance, add the
Socket.IO Redis adapter (Redis is already in compose).

**Runtime.** Each run is an asyncio task; model latency dominates, so one process handles
dozens of concurrent runs. What breaks first: CPU-bound embedding (if you switch to
sentence-transformers) blocks the event loop. Fix: run embeddings in a thread pool or a
separate service. Horizontal scaling of the runtime works for `StartRun` immediately
(stateless) and for `ResumeRun` as long as all replicas share the Postgres checkpointer
(ADR-0004). The in-process `RunStore` is per replica, but it is only a cache: on a miss the
engine rebuilds the run from the shared checkpoint (ADR-0006), so any replica can resume or
cancel any run.

**Postgres.** The event log is the write hot spot: about 7 rows per simple run. Even 50k
runs/day is trivial with the `(runId, seq)` index. Neon free storage (0.5 GB) runs out first:
move events to Mongo (`MONGO_URL`) or add retention.

## Failure modes

| Failure | What happens now | Improvement |
| --- | --- | --- |
| Runtime down | gRPC client reconnects with backoff; in-flight streams error; `RunsService.consume` marks the run `FAILED` with the gRPC message | Add a retry for `UNAVAILABLE` before marking failed; queue starts |
| Runtime restarts while a run waits for approval | The run is rebuilt from its Postgres checkpoint on the next `ResumeRun`/`GetRun`; seq continues from the gateway's `last_seq` (ADR-0006) | Recover eagerly at startup by listing waiting threads |
| Runtime restarts mid-node | Recovered as `FAILED` ("runtime restarted while the run was in progress"); the checkpoint before that node is kept | Offer "retry from last checkpoint" |
| RabbitMQ down | Runtime publishes in-process and `ReconnectingBus` retries with backoff, switching back when the broker is up; gateway consumer reconnects every 5 s and switches `relayEnabled` off so the direct path emits | Buffer events locally with a bounded queue |
| RabbitMQ starts after the runtime | Same as above: no restart needed (ADR-0007). Before this fix the runtime stayed in-process forever and the dashboard never updated | |
| Runaway run (loops, huge prompts) | `maxTotalTokens` ends it with `BUDGET_EXCEEDED`; an operator can `POST /runs/:id/cancel` | Dollar budgets from a per-model pricing table; per-call pre-checks in `ask()` |
| Postgres down | Gateway `POST /runs` fails (cannot create the record); runtime falls back to in-memory checkpointer at startup only | Health check gates traffic; checkpointer reconnect |
| LLM provider errors | Node raises, `@traced` emits `node_failed`, run ends `FAILED` | Retry with exponential backoff inside `ask()`, fall back to a second provider |
| Gateway crash mid-stream | Run continues in the runtime; events still reach the bus and the log misses them | Persist events from the bus consumer too (idempotent upsert already handles duplicates) |

## Back-pressure

gRPC server streaming has flow control built in: if the gateway reads slowly, the runtime's
`yield` blocks. The RabbitMQ consumer sets `prefetch(100)` so at most 100 unacked messages
are in flight per gateway. Socket.IO buffers per client; a slow browser tab accumulates
memory, so the next step is to drop `run.activity` broadcasts under pressure (they are only
hints) and keep `run.event`.

The model call is the slow part. Nothing today limits concurrent runs. At 10x, add a
semaphore per provider in `llm.py` (Groq free tier allows roughly 30 requests/min) and
return `RESOURCE_EXHAUSTED` from `StartRun` when the queue is deep.

## Idempotency

- **Starting a run.** `POST /runs` accepts an `Idempotency-Key` header stored in a unique
  column on `Run`. A retry returns the first run; two concurrent requests race on the unique
  index and the loser returns the winner's run. The dashboard sends a fresh UUID per submit.
- **Cancelling.** `POST /runs/:id/cancel` on a finished run is a no-op, so retries are safe.
- **Events.** `seq` is monotonic per run and the event log upserts on `(runId, seq)`, so at-
  least-once delivery from the bus is safe. The dashboard also dedupes by `seq`.
- **Approval.** `RunsService.approve` checks status and the runtime checks again
  (`FAILED_PRECONDITION`), so a double click resumes once.
- **Node side effects.** Code before `interrupt()` runs twice (ADR-0005). The `engineer`'s
  `act` node interrupts before executing any tool, and every tool that writes carries an
  idempotency key (run, tool, arguments) enforced by a unique column, so a replay, a retry or a
  resume after a restart cannot apply the effect twice (ADR-0008). Read-only tools may be
  retried; side-effect tools never are.

## Consistency

Run status lives in Postgres (gateway), the runtime's `RunStore` and the LangGraph checkpoint.
Postgres is the product's truth; the checkpoint is the runtime's truth; `RunStore` is a cache
rebuilt from the checkpoint on a miss. They can briefly disagree mid-stream, and the browser can
see an event over the bus before the gateway has written it to Postgres, which is why the run
page applies status and output from events and never lets a stale refetch move a finished run
backwards (ADR-0007).

## What breaks first at 10x, in order

1. Free-tier LLM rate limits. Add a per-provider semaphore and a second provider.
2. Neon storage from the event log. Move events to Mongo or add retention.
3. Render cold starts hurting p95. Keep one paid instance or move to an always-on VM.
4. Single runtime process for CPU-heavy embeddings. Separate embedding service.
5. Socket.IO fan-out beyond one gateway instance. Redis adapter.

Nothing in that list requires changing an agent.
