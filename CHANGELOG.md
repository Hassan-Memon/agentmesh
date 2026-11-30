# Changelog

All notable changes to AgentMesh are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added (decision routing, ADR-0011)
- **Prepared workflows.** Reviewed JSON scripts (`agentmesh_runtime/workflows/`, `WORKFLOWS_DIR`)
  for known operations: goal patterns, parameters, a typed task template, a report template.
  Three ship: beam bending check, thin-wall hoop stress, Euler buckling load.
- **`route` step** in the lead agent (`LEAD_ROUTER=off|deterministic|model`): an exact match
  plans from the script with no model; a small router model can match reworded goals; otherwise
  the lead model plans. A script run with a clean verification is reported from its template:
  zero model calls end to end.
- **`router` and `reporter` roles** (`MODEL_ROUTER`, `MODEL_REPORTER`), defaulting to the
  specialist's model: the large model plans, the small model does the rest.
- **Claude on Microsoft Foundry**: provider `anthropic-foundry`.
- **Formulas are validated with the plan**, so a malformed one gets the model's repair attempt.
- **Trace-based grading**: `eval_tasks.py --rescore` grades saved traces again without calling
  a model. The suite has an eleventh task (a reworded known operation).
- `infra/smoke.sh` scenarios 9 (prepared workflow, zero model calls) and 10 (budget stop,
  runtime restart, continue).

### Fixed
- The budget gate now runs inside the graph before each node. The first version stopped the
  run from the engine when the next node's start event arrived, by which time that node could
  already have begun a model call or a read-only tool.

### Added (lead and specialist agents, ADR-0010)
- **`lead` agent.** Plans an engineering goal as typed tasks (`calc`, `research`, `analysis`),
  delegates one task per graph step, verifies, and writes a report that cites board revisions.
  Specialists get a private context packet (their task, the board keys they declared with
  revisions, retrieved passages with provenance); the lead never sees their prompts.
- **Shared revisioned board.** Compare-and-set writes with a global revision, author and
  history; stale writes are recorded as conflicts, never applied. Checkpointed with the graph.
- **Decision routing.** `calc` tasks go to the deterministic calculator with no model call.
- **Independent verification.** Every formula is re-evaluated against the final board; stale
  reads fail the check; model-produced numbers are reported as unverified.
- **Model gateway.** Logical roles (`MODEL_LEAD`, `MODEL_SPECIALIST`) mapped to chains of exact
  model ids with fallback; every call records the model that served it, tokens, cost, latency.
- **Native Anthropic adapter** on the official `anthropic` SDK (Messages API): refusals raise
  so the fallback chain moves on; server-side refusal fallback on the models that support it.
- **Price profiles and a cost cap.** `max_cost_usd` on StartRun / `maxCostUsd` on `POST /runs`
  and `RUN_MAX_COST_USD`. Unknown models are reported as unpriced, never as free.
- **Continue.** `ResumeRun` with `{"mode": "continue"}` and `POST /runs/:id/continue` resume a
  run stopped by a budget, a cancel, a restart or a provider error from its last checkpoint.
- **Task suite.** Ten engineering tasks, a grader that reads the board, a per-configuration
  report with success, tokens, cost, latency and direct-route share, and JSONL traces. CI gates
  on the offline baseline.

### Changed
- The budget now stops a run when its next step starts (streams use `durability="sync"`), so
  the step that crossed the cap is checkpointed and a continue does not pay for it twice.
- A run that died mid-step is still reported FAILED after a restart, but is now continuable.
- `CANCELLED` and `BUDGET_EXCEEDED` payloads carry `resumable: true`.

### Added
- **Tool-using `engineer` agent.** A bounded think/act loop over typed tools: `knowledge_search`
  (read-only, retried), `calculator` (deterministic `ast` interpreter, no `eval`) and
  `record_note` (writes; needs human approval; applied exactly once through an idempotency
  key and `ON CONFLICT DO NOTHING`). New `TOOL_CALL` and `TOOL_RESULT` events, a tool log in
  the run output, tool arguments on the approval card, and `GET /tools`. (ADR-0008)
- **Real embeddings at zero cost.** `EMBEDDINGS_PROVIDER=fastembed` runs
  `BAAI/bge-small-en-v1.5` locally with ONNX (no key, no rate limit; baked into the runtime
  image). `gemini` uses `gemini-embedding-001` on the free tier, paced to its 100 texts per
  minute quota. One pgvector table per embedding model.
- **Real ingestion and a knowledge API.** Markdown-aware chunking with overlap, title and
  heading stored with every chunk, provenance on every hit, and idempotent ingestion per
  source (`inserted`, `replaced`, `unchanged`). `POST /knowledge/documents`,
  `POST /knowledge/search`, `GET /knowledge/stats`; gRPC `IngestDocument`, `SearchKnowledge`,
  `GetKnowledgeStats`, `ListTools`. `infra/ingest_docs.py` ingests `docs/` over the API. A
  Knowledge page in the dashboard shows scores against the relevance floor.
- **Measured relevance.** A golden set of 34 questions over 19 documents and an evaluation
  harness reporting hit@1, hit@5, recall@5, MRR and nDCG@5 per embedding model, plus a
  relevance floor calibrated on off-topic questions. Local model: hit@5 0.941, MRR 0.854
  (hash baseline 0.676 and 0.423; Gemini 1.000 and 0.971). Report in
  `docs/evals/retrieval-report.md`; `tests/test_evals.py` gates CI on the baseline. (ADR-0009)
- **Fixed limits.** Run input (8,000 characters, was 20,000), document size, chunks per
  document and in total, query length, result count, tool rounds, tool calls per round, tool
  output size, tool timeout and embedding calls per minute. Requests over a limit are refused
  with the number in the message before any work is done.
- 57 more runtime tests (96 in total) and 8 more gateway tests (31 in total). `infra/smoke.sh`
  gained four scenarios: knowledge API, tools with restart recovery and an exactly-one-note
  check in Postgres, tools with cancellation, tools with a token budget.

### Added (docs)
- `docs/roadmap.md`: the five known limits and the order to remove them.
- README: a sequence diagram for a tool-using run with an approved write.
- The browser demo (Cloudflare) now simulates the `engineer` agent: tool calls, the approval
  card with the exact `record_note` arguments, and the evidence table.

### Changed
- Semantic memory uses a connection pool instead of one connection, and embedding runs in a
  worker thread, so a long ingest no longer stalls other runs' event streams.
- The researcher agent goes through the same knowledge service as the tools, so it gets the
  relevance floor: an off-topic question now reaches the model with no context instead of
  four unrelated passages.
- Seed documents are ingested through the public ingestion path with `seed://` sources. The
  old `agent_memories` table is no longer read and can be dropped.

### Fixed
- `infra/ingest_docs.py` skips files that git ignores (`.gitignore`, `.git/info/exclude`), so
  local-only notes inside the repo folder never reach the knowledge base. `--include-ignored`
  overrides. Paths go to `git check-ignore -z` as bytes: in text mode Windows adds `
` to each
  path and nothing matches.
- The engineer's forced final answer (when the tool-round limit is reached) used
  `tool_choice="none"`, which Groq rejects with HTTP 400 when the model still wants a tool.
  The final round is now a plain completion with the tool results given as text. (ADR-0008)
- Tool calling on Gemini failed on the second model call with a bare HTTP 400. Gemini's thinking
  models require each tool call's `thought_signature` to be sent back, and `langchain-openai`
  drops it. The Gemini adapter now round-trips it (stored on the message, so it also survives a
  restart). Found by running the 8-scenario smoke test on the second model. (ADR-0008)
- `docker compose build` sent the local `node_modules` and `.venv` folders (700+ MB) as build
  context because the repo root had no `.dockerignore`. Now under 1 MB.

### Added (earlier in this release)
- **Recovery after a runtime restart.** The runtime's in-memory run store is now a cache: on a
  miss, `ResumeRun` and `GetRun` rebuild the run from the LangGraph checkpoint (agent name,
  metadata and token cap are stored in graph state). The gateway passes `last_seq` on resume so
  event numbering continues. A paused run really does survive `docker compose restart
  agent-runtime` now. (ADR-0006)
- **Cancellation.** `CancelRun` RPC, `POST /runs/:id/cancel`, `CANCELLED` status and event, and a
  Cancel button on the run page. A running run has its in-flight model call cancelled; a waiting
  run is finalised; finished runs are a no-op.
- **Token budgets.** `max_total_tokens` on `StartRun` (`maxTotalTokens` on `POST /runs`, default
  `RUN_MAX_TOTAL_TOKENS`). When cumulative usage passes the cap the graph is closed and the run
  ends with a `BUDGET_EXCEEDED` event and status `FAILED`. The run form has a budget field.
- **Markdown output.** Answers, drafts, outlines and review notes render as Markdown (bold,
  lists, code, tables) with `react-markdown` and `remark-gfm`, instead of showing raw `**`.
  Raw HTML in model output is not rendered, so it cannot inject markup.
- **Idempotent starts.** `POST /runs` honours an `Idempotency-Key` header backed by a unique
  column; retries return the first run. The dashboard sends a fresh key per submit.
- 14 runtime tests (`tests/test_durability.py`), 2 gRPC tests, 3 bus tests and 12 gateway tests
  for the above.
- Docs: ADR-0006 and ADR-0007; the learn track (walkthrough, trade-offs, concepts on
  checkpoints, brokers, WebSockets and Next.js, new exercises 4b, 5b, 11, 11b), the
  deploy guide and package READMEs updated.

- `infra/smoke.sh`: end-to-end check of restart recovery, cancel, budget and idempotency against
  the running Compose stack. Verified with the stub model, Groq `openai/gpt-oss-20b` and Gemini
  `gemini-3.5-flash`.

### Changed
- Prisma migration `20261129000000_cancel_and_idempotency` adds `CANCELLED` to `RunStatus` and
  `Run.idempotencyKey`.

### Fixed
- `docker compose up` never saw the repo-root `.env` (Compose reads the one next to the compose
  file), so API keys and `DEMO_MODE=0` were silently ignored. The runtime service now loads
  `../.env` with `env_file`, and the `environment` block no longer repeats those variables, which
  would have overridden the file with empty defaults.
- The Compose dashboard showed "Gateway not reachable" on every page: server components fetched
  `http://localhost:4000`, which inside the dashboard container is the dashboard itself. Server-side
  requests now use `GATEWAY_INTERNAL_URL` (set to `http://gateway:4000` in Compose); the browser
  keeps using `NEXT_PUBLIC_GATEWAY_URL`.
- Runs looked stuck at "Running" in the dashboard although they had finished. Three causes, all
  fixed and checked in a headless browser:
  - The runtime tried RabbitMQ once at startup. After a restart of all containers it started a
    few seconds before the broker, fell back to an in-process bus for good, and published
    nothing, while the gateway (connected to RabbitMQ) waited for broker events. The new
    `ReconnectingBus` keeps retrying in the background and switches over once connected.
  - A fast run could finish before the page joined its WebSocket room. The run page now refetches
    the run and its event log after every acknowledged join, and polls every 4 s until the run
    is finished.
  - Over the bus the browser can see DONE before the gateway has saved the output, so a refetch
    returned no output. The page now applies status, output and errors from the events
    themselves, and a stale refetch can no longer move a finished run backwards.

## [0.1.0] - 2026-11-10

First public release. This repository previously held FastAPI book exercises from 2023. That
code was removed and the repository was rebuilt as AgentMesh.

### Added
- **Contract:** `proto/agentmesh/v1/agent.proto` defines `AgentService` with `ListAgents`,
  `StartRun` (a server stream of run events), `ResumeRun` and `GetRun`. Python stubs are
  generated and committed.
- **Agent runtime (Python):** a gRPC server hosting three LangGraph agents. `researcher` answers
  with retrieval over pgvector, `writer` drafts in two steps, and `reviewer` pauses for human
  approval with LangGraph `interrupt()` and resumes with `Command`. Runs are checkpointed in
  Postgres, with an in-memory fallback. A context-window budget trims messages by token count.
- **Event bus:** one async interface with RabbitMQ (aio-pika), Kafka or Redpanda (aiokafka) and
  in-memory adapters. Every node start and finish, token count, interrupt and completion is
  published as a run event.
- **Gateway (Nest.js 11):** REST endpoints for agents and runs, human approval, a Socket.IO
  channel that relays bus events to browsers, a gRPC client, and Prisma persistence in Postgres
  with optional MongoDB for the event log.
- **Dashboard (Next.js 15):** agents, runs, a live run timeline, an approval card and a new-run
  form, with light and dark themes.
- **Demo mode:** with `NEXT_PUBLIC_DEMO_MODE=1` the dashboard uses an in-browser simulation that
  matches the gateway's API and event shapes, with a banner on every page saying so.
- **Deployment:** a Docker Compose stack with Postgres and pgvector, RabbitMQ and Redis, plus
  optional Redpanda, MongoDB and Ollama profiles. The demo is deployed to Cloudflare Workers
  through OpenNext at https://agentmesh.hassan-memon.workers.dev.
- **CI:** GitHub Actions lint and test the runtime, the bus, the gateway and the dashboard, and
  validate the Compose file.
- **Documentation:** five architecture decision records, positioning, a free-tier deploy guide,
  and a teaching track in `docs/learn/`.

### Fixed
- The gateway no longer blocks startup when Postgres is unreachable.
- The production image now runs database migrations and fails loudly if they fail.
- LangGraph approval pauses are no longer reported as node failures.
- The dashboard header, demo banner and run timeline now fit phone screens without sideways
  scrolling.

[0.1.0]: https://github.com/Hassan-Memon/agentmesh/commits/main
