# AgentMesh

**The open, self-hostable agent operating platform.** Run LangGraph agents as independent
microservices, coordinate them over an event bus, watch them live, and keep humans in the loop.
A vendor-neutral alternative to OpenAI's Agents platform that runs on your laptop, your VPC,
or free tiers.

[![ci](https://github.com/Hassan-Memon/agentmesh/actions/workflows/ci.yml/badge.svg)](https://github.com/Hassan-Memon/agentmesh/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)
![python](https://img.shields.io/badge/python-3.12%2B-3776AB)
![node](https://img.shields.io/badge/node-22-339933)

**Verified end to end:** 8 scenarios on real Postgres, pgvector and RabbitMQ, passing with two
model providers (Groq and Gemini), including a runtime restart while a write waits for approval.
[Details](#status).

> **Live demo: [agentmesh.hassan-memon.workers.dev](https://agentmesh.hassan-memon.workers.dev).**
> The dashboard runs with a simulated backend inside your browser. Start an `engineer` run, watch
> it call tools, and approve the exact write it asks for. To run the real services, follow the
> [Quickstart](#quickstart-no-api-keys-needed).

## Why

Hosted agent platforms are convenient until you need to run a different model, keep data in
your own network, or understand why a run did what it did. AgentMesh keeps the pieces you
actually want (durable runs, live observability, human approval, pluggable brokers and models)
and leaves out the lock-in:

- **Any model.** Ollama, Groq, Gemini, OpenRouter, or any OpenAI-compatible endpoint
  (including [OpenInfer](https://github.com/Hassan-Memon/openinfer)), plus a native
  Anthropic Messages API adapter (first-party or through Microsoft Foundry). A stub model makes `docker compose up` work with zero API keys.
- **A lead agent with specialists.** The `lead` agent plans an engineering task as typed
  tasks, delegates each to a specialist that sees only its own context packet, shares
  results on a revisioned compare-and-set board, re-checks every formula without a model,
  and writes a report that cites board revisions. Formulas never reach a model: the
  calculator answers them. ([ADR-0010](docs/adr/0010-lead-specialist-model-roles-and-safe-continue.md))
- **Known operations cost no inference.** Before planning, the lead agent's `route` step
  checks a library of reviewed workflow scripts: an exact match runs with no model call at
  all (planned, computed, verified, reported from a template); a reworded goal can be matched
  by a small router model; only an unknown goal reaches the large model. On the task suite
  this cut large-model tokens by 67% at the same 11/11 pass rate.
  ([ADR-0011](docs/adr/0011-decision-routing-prepared-workflows-and-small-model-roles.md))
- **Models by role, priced.** Agents ask for a role (`lead`, `specialist`, `router`, `reporter`), configuration
  maps it to a chain of exact model ids with fallback (`MODEL_LEAD=anthropic:claude-opus-5-5,groq:openai/gpt-oss-120b`).
  Every call records the model that served it, its tokens and its price; a model with no
  price profile is reported as unpriced, never as free.
- **Agents as services.** Python LangGraph graphs behind a gRPC contract. The TypeScript
  gateway never imports Python; it speaks protobuf.
- **Events, not polling.** Every node start, node finish, token usage report, interrupt and
  completion is a `RunEvent` on RabbitMQ (Kafka/Redpanda optional) and on a WebSocket.
- **Humans in the loop by design.** The `reviewer` agent pauses with LangGraph `interrupt()`;
  the dashboard shows an approval card; `POST /runs/:id/approve` resumes from the checkpoint,
  even after the runtime was restarted in between (the run record is rebuilt from the checkpoint).
- **Bounded, stoppable, and continuable.** `POST /runs/:id/cancel` stops a run mid-node;
  `maxTotalTokens` and `maxCostUsd` on `POST /runs` end it with `BUDGET_EXCEEDED` when a cap is
  passed; `POST /runs/:id/continue` picks a stopped run (budget, cancel, restart, provider
  error) up from its last checkpoint without re-running or re-paying for finished steps; an
  `Idempotency-Key` header makes retried starts return the same run.
- **Tools that are safe to run.** The `engineer` agent calls typed tools in a bounded loop.
  Arguments are validated against a schema, reads are retried, and a tool that writes needs
  human approval and carries an idempotency key, so a retry, a replayed node or a restart
  cannot apply the effect twice. ([ADR-0008](docs/adr/0008-typed-tools-approval-and-exactly-once-effects.md))
- **Retrieval you can measure.** Real embeddings at zero cost (a local ONNX model by default,
  Gemini's free tier optional), idempotent ingestion with provenance on every chunk, a
  relevance floor, and a golden-set evaluation with hit@k, MRR and nDCG that gates CI.
  ([ADR-0009](docs/adr/0009-knowledge-ingestion-and-measured-relevance.md),
  [report](docs/evals/retrieval-report.md))
- **Fixed limits everywhere.** Run input, document size, chunk counts, query length, tool
  steps, tool output and embedding calls per minute are all bounded and configurable, so a
  free tier cannot be drained by one request.
- **Memory with a strategy.** Short-term state in the graph, episodic memory in Postgres
  checkpoints, semantic memory in pgvector with an HNSW index, and a context-window budgeter
  that trims by token count.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    D[Dashboard<br/>Next.js 15]
  end

  subgraph Gateway["apps/gateway (Nest.js 11)"]
    R[REST controllers]
    W[Socket.IO namespace /runs]
    C[amqplib consumer]
    P[(Postgres via Prisma<br/>runs + event log)]
  end

  subgraph Runtime["services/agent-runtime (Python)"]
    G[gRPC AgentService]
    E[Run engine]
    A1[researcher]
    A2[writer]
    A3[reviewer + HITL]
    A4[engineer + tools]
    T[Tool executor<br/>knowledge_search / calculator / record_note]
    V[(pgvector memory)]
    K[(LangGraph checkpoints)]
  end

  B{{RabbitMQ<br/>topic exchange agentmesh.events}}
  L[LLM provider<br/>Ollama / Groq / Gemini / OpenRouter / OpenInfer / stub]

  D -- HTTP --> R
  D <-- WebSocket --> W
  R -- gRPC StartRun / ResumeRun / GetRun / CancelRun --> G
  G --> E
  E --> A1 & A2 & A3 & A4
  A1 --> V
  A4 --> T
  T --> V
  E --> K
  A1 & A2 & A3 & A4 --> L
  E -- publish RunEvent --> B
  B -- consume run.# --> C
  C --> W
  R --> P
  C --> P
```

### A tool-using run with an approved write

```mermaid
sequenceDiagram
  autonumber
  participant U as Dashboard
  participant GW as Gateway (Nest)
  participant RT as Runtime (engineer agent)
  participant T as Tool executor
  participant PG as Postgres

  U->>GW: POST /runs {agent: "engineer", input}
  GW->>RT: StartRun  [server stream]
  RT->>RT: think: model asks for calculator + knowledge_search
  RT->>T: calculator(expression)
  T-->>RT: 25.010004 (deterministic, no model call)
  RT->>T: knowledge_search(query)
  T-->>RT: passages with source, heading, score above the floor
  RT->>RT: think: model asks for record_note
  RT-->>GW: INTERRUPT {kind: tool_approval, tool_calls: [record_note + args]}
  GW-->>U: approval card shows the exact arguments
  Note over RT,PG: the runtime may restart here: the run is in the checkpoint
  U->>GW: POST /runs/:id/approve {approved: true}
  GW->>RT: ResumeRun
  RT->>T: record_note(args) with idempotency key = hash(run, tool, args)
  T->>PG: INSERT ... ON CONFLICT (idempotency_key) DO NOTHING
  PG-->>T: one row (a replay or retry gets the same row back)
  RT->>RT: think: final answer with citations
  RT-->>GW: DONE {answer, tool_calls, sources}
  GW-->>U: evidence table and sources
```

<details>
<summary><strong>The event path of a basic approval run</strong> (gRPC stream, RabbitMQ, WebSocket, Postgres)</summary>

```mermaid
sequenceDiagram
  autonumber
  participant U as Dashboard
  participant GW as Gateway (Nest)
  participant RT as Runtime (gRPC)
  participant LG as LangGraph
  participant MQ as RabbitMQ
  participant PG as Postgres

  U->>GW: POST /runs {agent: "reviewer", input}
  GW->>PG: insert Run(status=queued)
  GW->>RT: StartRun(run_id, agent, input)  [server stream]
  RT->>LG: graph.astream(thread_id=run_id)
  LG-->>RT: node_started / node_finished / usage
  RT-->>MQ: publish RunEvent (routing key run.<id>.<type>)
  RT-->>GW: stream RunEvent
  MQ-->>GW: consumer receives RunEvent
  GW-->>U: ws "run.event"
  LG-->>RT: __interrupt__ (needs human approval)
  RT-->>GW: RunEvent INTERRUPT
  GW->>PG: Run.status = waiting_approval
  GW-->>U: approval card
  U->>GW: POST /runs/:id/approve {approved: true}
  GW->>RT: ResumeRun(run_id, approved)  [server stream]
  RT->>LG: Command(resume=...) from checkpoint
  LG-->>RT: finalize -> done
  RT-->>GW: RunEvent DONE (output)
  GW->>PG: Run.status = completed, output
  GW-->>U: ws "run.event" DONE
```

</details>

## Repository layout

```
apps/gateway            Nest.js 11 REST + Socket.IO gateway, gRPC client, Prisma, RabbitMQ consumer
apps/dashboard          Next.js 15 App Router dashboard (agents, runs, live timeline, HITL, knowledge page)
services/agent-runtime  Python gRPC server: LangGraph agents, typed tools, knowledge service, run engine,
                        retrieval evaluation (agentmesh_runtime/{agents,tools,memory,runs,evals})
packages/bus            Python event-bus abstraction (in-memory, RabbitMQ, Kafka, reconnecting wrapper)
proto/agentmesh/v1      agent.proto: the contract between gateway and runtime
infra/                  docker-compose.yml, Postgres init, smoke.sh (8 end-to-end scenarios), ingest_docs.py
docs/                   ADRs, evaluation report, roadmap, positioning, deploy guide, docs/learn teaching track
```

## Quickstart (no API keys needed)

```bash
git clone https://github.com/Hassan-Memon/agentmesh && cd agentmesh
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build
```

Then open:

| URL | What |
| --- | --- |
| http://localhost:3000 | Dashboard |
| http://localhost:4000/health | Gateway health |
| http://localhost:4000/agents | Agent registry (JSON) |
| http://localhost:15672 | RabbitMQ management (agentmesh / agentmesh) |

Start a run from the dashboard ("New run"), pick `reviewer`, watch the timeline fill, and
approve it when the card appears. With `DEMO_MODE=1` the LLM is a deterministic stub, so the
whole thing runs offline. To use a real model set `DEMO_MODE=0`, `LLM_PROVIDER` and
`LLM_MODEL` in the repo-root `.env`, which the runtime container loads (for example `groq` with
`openai/gpt-oss-20b` and `GROQ_API_KEY`, `gemini` with `gemini-3.5-flash` and `GEMINI_API_KEY`,
or `--profile local-llm` for Ollama), then `docker compose -f infra/docker-compose.yml up -d
agent-runtime`. Switching models is that one change.

### Run the pieces individually

```bash
# Python runtime (tests use the in-memory bus and in-memory checkpointer)
cd services/agent-runtime
uv sync
DEMO_MODE=1 uv run pytest
uv run python -m agentmesh_runtime            # gRPC on :50051

# Gateway
cd apps/gateway
npm ci && npx prisma generate
npm run build && npm test
npm run start:dev                               # REST + WS on :4000

# Dashboard
cd apps/dashboard
npm ci && npm run dev                           # :3000
```

## API surface

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/agents` | List registered agents (via gRPC `ListAgents`) |
| POST | `/runs` | Start a run `{agent, input, metadata?, maxTotalTokens?, maxCostUsd?}`; returns the run record. Optional `Idempotency-Key` header: a retry returns the same run |
| GET | `/runs` | List recent runs |
| GET | `/runs/:id` | Run record with status, output and interrupt payload |
| GET | `/runs/:id/events` | Persisted event log for the run |
| POST | `/runs/:id/approve` | Resume a run waiting on a human `{approved, feedback?}`. Works after a runtime restart |
| POST | `/runs/:id/cancel` | Stop a RUNNING or WAITING_APPROVAL run `{reason?}`; no-op on finished runs |
| POST | `/runs/:id/continue` | Continue a FAILED or CANCELLED run from its last checkpoint `{maxTotalTokens?, maxCostUsd?}` |
| WS | `/runs` namespace | `join` a run id, receive `run.event` messages |
| POST | `/knowledge/documents` | Chunk, embed and store a document `{title, text, source?}`. Idempotent per `source`: returns `inserted`, `replaced` or `unchanged` |
| POST | `/knowledge/search` | Semantic search `{query, k?, minScore?}`; hits carry score, title, source and heading. Hits under the relevance floor are dropped |
| GET | `/knowledge/stats` | Documents, chunks, embedding model, relevance floor and every fixed limit |
| GET | `/tools` | Tools agents may call, with JSON Schema and side-effect / approval flags |

The gRPC contract lives in [`proto/agentmesh/v1/agent.proto`](proto/agentmesh/v1/agent.proto):
`ListAgents`, `StartRun` (stream), `ResumeRun` (stream), `GetRun`, `CancelRun`, `ListTools`,
`IngestDocument`, `SearchKnowledge`, `GetKnowledgeStats`.

Run statuses: `QUEUED`, `RUNNING`, `WAITING_APPROVAL`, `COMPLETED`, `REJECTED`, `FAILED`, `CANCELLED`.
Event types: `RUN_STARTED`, `NODE_STARTED`, `NODE_FINISHED`, `TOKEN_USAGE`, `INTERRUPT`, `RESUMED`,
`DONE`, `FAILED`, `LOG`, `CANCELLED`, `BUDGET_EXCEEDED`, `TOOL_CALL`, `TOOL_RESULT`. See
[ADR-0006](docs/adr/0006-cancel-budget-recovery.md) for how cancel, budgets and restart recovery work.

## Tools and knowledge in five minutes

```bash
docker compose -f infra/docker-compose.yml up --build -d
python infra/ingest_docs.py            # ingest docs/ over the HTTP API; run it twice: all "unchanged"
```

Open http://localhost:3000/knowledge, search, and compare the scores with the relevance
floor. Then start a run with the `engineer` agent: it searches, calculates with the
`calculator` tool, and stops for approval before `record_note` writes anything.

| Tool | Kind | What it guarantees |
| --- | --- | --- |
| `knowledge_search` | read-only | Passages with source, heading and similarity score; nothing under the floor |
| `calculator` | read-only | Exact arithmetic from an `ast` whitelist interpreter; no model call, no `eval` |
| `record_note` | writes | Human approval of the exact arguments; applied exactly once (idempotency key) |

Retrieval quality on the repository's own docs (34 paraphrased questions, 19 documents):

| Embedding model | hit@1 | hit@5 | MRR | nDCG@5 | query p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| hash baseline | 0.265 | 0.676 | 0.423 | 0.406 | 3 ms |
| `BAAI/bge-small-en-v1.5` (local, default) | 0.765 | 0.941 | 0.854 | 0.827 | 36 ms |
| `gemini-embedding-001` (free tier) | 0.941 | 1.000 | 0.971 | 0.945 | 406 ms |

Reproduce with `uv run python -m scripts.eval_retrieval --providers stub,fastembed,gemini`
in `services/agent-runtime`.

## Free deploy path

Everything below is a free tier. Full steps in [`docs/deploy.md`](docs/deploy.md).

| Component | Where | Notes |
| --- | --- | --- |
| Dashboard | Vercel (Hobby) | `apps/dashboard` as root, set `NEXT_PUBLIC_GATEWAY_URL` |
| Dashboard demo (no backend) | Cloudflare Workers (free) | `npm run cf:deploy` in `apps/dashboard`; simulated backend in the browser, live at https://agentmesh.hassan-memon.workers.dev |
| Gateway | Render free web service | Dockerfile `apps/gateway/Dockerfile`, context repo root |
| Agent runtime | Render free web service | Dockerfile `services/agent-runtime/Dockerfile`; gRPC over HTTP/2 |
| Postgres + pgvector | Neon free | `DATABASE_URL` for both gateway and runtime |
| RabbitMQ | CloudAMQP "Little Lemur" | `BUS_URL` and `RABBITMQ_URL` |
| MongoDB (optional) | Atlas M0 | `MONGO_URL` enables the Mongo event log |
| LLM | Groq / Gemini / OpenRouter free API, or Ollama locally | `LLM_PROVIDER` |
| Embeddings | Local ONNX model inside the runtime, or Gemini free tier | `EMBEDDINGS_PROVIDER` (`fastembed` needs about 300 MB of RAM) |

## Learn from it

`docs/learn/` is a short teaching track written for a Python developer meeting Node, Nest,
Next, gRPC and message brokers for the first time:

1. [Architecture walkthrough](docs/learn/01-architecture-walkthrough.md)
2. [System design trade-offs](docs/learn/02-system-design-tradeoffs.md)
3. [Concepts](docs/learn/03-concepts/) (gRPC, brokers, Nest DI, App Router, WebSockets vs SSE vs WebRTC, Prisma, Docker multi-stage, LangGraph interrupts, pgvector HNSW, context budgeting)
4. [Run it yourself](docs/learn/05-run-it-yourself.md)

Architecture decisions are in [`docs/adr/`](docs/adr/). Who this is for and why it wins is in
[`docs/positioning.md`](docs/positioning.md).

## Status

MVP, version 0.1.0. See [CHANGELOG.md](CHANGELOG.md) for the full history.

| Check | Result |
| --- | --- |
| Offline tests | 127 agent-runtime (plus 1 opt-in gate on the local embedding model), 12 event-bus, 34 gateway |
| Lead agent task suite | 11 engineering tasks; Groq `gpt-oss-120b` + `gpt-oss-20b` pass 11/11 with and without routing; see [the report](docs/evals/tasks-report.md) |
| Builds | Gateway and dashboard lint and build cleanly; all three Docker images build |
| End to end, Groq `openai/gpt-oss-20b` | All 8 scenarios below pass (29 November 2026) |
| End to end, Gemini `gemini-3.5-flash-lite` | All 8 pass, as 1-4 and 5-8 in two runs (the free tier allows 20 requests per model per day) |
| Browser | Knowledge page and a full `engineer` run driven in a headless browser, no console errors |

The end-to-end test is `infra/smoke.sh`, run against the full `docker compose up` stack: real
Postgres with pgvector, RabbitMQ, gateway, runtime with the local embedding model, dashboard.

| # | Scenario | What is checked |
| --- | --- | --- |
| 1 | Restart recovery | A reviewer run pauses for approval, the runtime container is restarted, the run is approved and completes; event seq 1..12 has no gap |
| 2 | Cancellation | A waiting run is cancelled; approving it afterwards returns 409 |
| 3 | Token budget | A writer with a 1-token cap ends with `BUDGET_EXCEEDED` |
| 4 | Idempotent start | Two `POST /runs` with the same `Idempotency-Key` return one run |
| 5 | Knowledge API | Ingest gives `inserted`, `unchanged`, then `replaced` after an edit; search returns the edited text with its source; an off-topic question returns nothing; oversized inputs are rejected |
| 6 | Tools with a restart | The `engineer` calculates (25.010004), pauses before `record_note`, the runtime is restarted, the write is approved; Postgres holds exactly one note; event seq 1..22 has no gap |
| 7 | Tools with cancel | Cancelling while a write waits for approval writes nothing |
| 8 | Tools with a budget | A 1-token cap stops the engineer before any tool runs |
| 9 | Lead agent, known operation | A beam check runs from a prepared workflow: three formulas computed and re-verified, the report rendered from the template, zero model calls |
| 10 | Lead agent, continue | A 1-token cap stops the run after the plan, the runtime is restarted, `POST /runs/:id/continue` finishes it; the plan step ran once and event seq has no gap |

```bash
docker compose -f infra/docker-compose.yml up --build -d
python infra/ingest_docs.py  # index docs/ (safe to repeat)
bash infra/smoke.sh          # prints PASS per scenario, exits non-zero on the first failure
```

Switching the model is one `.env` change (`LLM_PROVIDER`, `LLM_MODEL`) and a runtime restart.
Running the same suite on the second provider found a real bug the first could not: Gemini's
tool calls carry a `thought_signature` that must be sent back, and `langchain-openai` drops it.
The Gemini adapter now round-trips it
([ADR-0008](docs/adr/0008-typed-tools-approval-and-exactly-once-effects.md)).

**Not yet verified:** the Kafka adapter against a broker, and OpenRouter end to end.
**Not built yet:** authentication and multi-tenancy, parallel fan-out of a lead agent's
tasks, memory shared across runs, and hybrid (keyword plus vector) retrieval. See the roadmap.

## Roadmap

The limits that are built in on purpose today (per-step approval, content-keyed idempotency,
single-process cancel, no authentication, a small golden set) and the order to remove them are
in [docs/roadmap.md](docs/roadmap.md).

## License

Apache-2.0. Copyright 2026 Hassan Memon.
