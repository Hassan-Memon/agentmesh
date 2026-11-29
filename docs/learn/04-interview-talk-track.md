# 04. Interview talk track

## The two-minute version

"AgentMesh is an open, self-hostable platform for running LangGraph agents as services.
Agent frameworks stop at the graph; hosted platforms add runs, observability and approvals
but lock you to one vendor. AgentMesh gives you those pieces on any model and any cloud.

Three services: a Next.js 15 dashboard, a Nest.js 11 gateway with REST and Socket.IO, and a
Python runtime hosting the graphs behind a gRPC contract. Every node start, node finish,
token count, interrupt and completion becomes a RunEvent on RabbitMQ; the gateway relays it
to the browser and persists it with Prisma. Human approval is one `interrupt()` call: the run
checkpoints to Postgres, the dashboard shows an approval card, and approving resumes it from
the checkpoint, even after the runtime restarted. Runs can be cancelled mid-model-call, capped
by a token budget, and started idempotently, and each of those is an ordinary event in the
trace.

Model, broker, vector store and event log each sit behind a small interface with an
env-selected adapter, so it runs with `docker compose up` and zero API keys, and deploys on
free tiers."

## The fifteen-minute version

Walk the README sequence diagram, then go deeper on four points:

1. **Contract.** `agent.proto`: four RPCs, server streaming for runs, JSON for agent-specific
   payloads, typed fields for shared ones. proto-loader on Node, generated stubs on Python
   (ADR-0001).
2. **Events.** `tracing.py` emits node events through LangGraph's custom stream; `engine.py`
   has one `_stream` for start and resume; `BusState` stops the gateway's two relay paths from
   duplicating (ADR-0002).
3. **HITL and durability.** `reviewer.py`, the replay semantics of `interrupt()`, thread id
   equals run id (ADR-0005); recovery from the checkpoint, cancel and budgets (ADR-0006).
   Live demo: pause a reviewer, `docker compose restart agent-runtime`, approve, show seq
   1..12 in `/runs/:id/events`.
4. **Memory.** State, checkpoints, pgvector with HNSW, and the context budgeter as the valve
   to the model (ADR-0004).

Close with what breaks first at 10x (lesson 02).

## Numbers to quote

- 39 offline runtime tests in under 10 s; 12 bus tests; 23 gateway Jest tests with mocked
  gRPC and Prisma; `infra/smoke.sh` against the real stack with the stub, Groq and Gemini.
- 5 RPCs, 11 event types, 7 run statuses.
- A researcher run emits 7 events; a reviewer run emits 12 (6 before the pause, 6 after).
- Context budget 6000 tokens by default, tiktoken with a chars/4 fallback.
- At-least-once delivery, deduplicated by per-run `seq`; event log upserts on `(runId, seq)`.
- Free deploy: Vercel, two Render services, Neon, CloudAMQP. Cost zero, 30 to 60 s cold start.

## Likely questions

**1. Why gRPC, not REST, between gateway and runtime?** Streaming with flow control and a
typed, versioned contract across two languages. Browsers cannot speak gRPC; hiding that is the
gateway's job.

**2. Is a gRPC stream plus a bus redundant?** No. The stream is the control path that drives
status and persistence. The bus is fan-out to anyone (replicas, audit, billing) without the
runtime knowing them. If the bus is down, the stream still works.

**3. How do you avoid duplicate events?** One relay path at a time (`BusState`), a monotonic
`seq` per run, upserts in the log and dedupe in the dashboard.

**4. The runtime dies while a run awaits approval. Then what?** Nothing is lost: the
checkpoint is in Postgres keyed by run id and any runtime sharing the database can resume it.
The runtime's own run store is only a cache; on a miss `RunEngine.lookup()` rebuilds the record
from `graph.aget_state()` and the gateway passes `last_seq` so numbering continues (ADR-0006).
I found this was broken on 29 November while re-reading my own code, and fixed it with a test
that resumes on a second engine sharing only the checkpointer.

**5. Why Nest over plain Express?** Modules, DI, DTO validation, WebSocket gateways and a
testing module for mocked service tests. It is Express underneath.

**6. Why pgvector, not a vector database?** One database, one free tier, and HNSW is enough
to tens of millions of vectors. `SemanticMemory` is the seam for Qdrant later.

**7. Back-pressure?** gRPC streaming blocks a fast producer, RabbitMQ `prefetch(100)` caps
in-flight messages. The real limit is model rate limits; next step is a per-provider
semaphore in `llm.py`.

**8. Keeping prompts inside the context window?** Every call goes through `ask()`, which keeps
system messages, keeps the newest, truncates rather than drops the current turn, and reports
what it trimmed.

**9. Auth and multi-tenancy?** A Nest guard plus Socket.IO middleware validating JWTs; tenant
id in `metadata`, which already rides on every event, plus a `tenantId` column. The runtime
does not change.

**10. How do you stop a run, and how do you bound what it spends?** `CancelRun` cancels the
asyncio task driving the graph and `aclosing()` shuts the LangGraph stream, so the in-flight model
call dies; the stream ends with one `CANCELLED` event. `max_total_tokens` is checked after every
usage report; passing it raises inside the stream and ends the run with `BUDGET_EXCEEDED`. Both
are ordinary events in the trace. `POST /runs` takes an `Idempotency-Key` so retries never start
a second run.

**Bugs worth telling (each one found by running the real stack, not by tests).**
The unit tests were green the whole time. Running `docker compose up` with a real model found
four bugs: the resume path only worked inside one process (fixed by rebuilding from the
checkpoint); Compose never passed the repo-root `.env` to the runtime, so keys were silently
ignored; server-rendered pages called `localhost:4000` from inside the dashboard container;
and a runtime that started a few seconds before RabbitMQ stayed on an in-process bus forever,
so the dashboard froze at "Running" while the run had finished. The lesson: an end-to-end
smoke test against the real topology is worth more than another unit test (ADR-0007).

**11. What would you do with more time?** A typed tool layer with an effect-id ledger so a
native action replayed after a crash is a no-op; a lead agent that delegates to specialists with
private contexts and shared revisioned state; dollar budgets from a per-model pricing table;
logical model roles with pinned versions and fallback chains; a golden-task evaluation suite;
generated TypeScript types from the proto; token streaming to the dashboard.
