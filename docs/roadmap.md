# Roadmap: the known limits, and the order to remove them

AgentMesh 0.1 is verified end to end (see the README status section), and five limits are
written down in the ADRs. This is the plan for them, in build order. Each step says what exists
today, the smallest change that removes the limit, and what "done" means. Sizes are estimates
for one engineer.

**Order and why:** per-call approval (1) and the idempotency policy (2) are small and finish the
tool story. Cancel across replicas (3) is what the first second replica needs. Authentication
(4) is the largest and gates any multi-user deployment. The golden set (5) is ongoing and
decides every retrieval change after it. Lead/specialist delegation, the biggest remaining gap,
builds on 1 to 3, which is why it comes after them.

## 1. Approval per call, not per step (small, about a day)

**Today:** if the model asks for two writes in one round, one Approve covers both. The card
shows all of them, but it is one decision (`agents/engineer.py`, the `act` node).

1. Accept a `decisions` map in the resume value: `{call_id: {approved, feedback}}`. Keep the
   single `approved` flag as the fallback, so older clients keep working.
2. In `act`, look each gated call up by its own id instead of using the shared decision.
3. No proto or gateway change: `ResumeRunRequest.resume_payload_json` and `ApproveRunDto.payload`
   already carry structured resume values.
4. In `approval-card.tsx`, give each listed call its own Approve/Reject and send the map.
   Mirror it in the browser demo (`lib/demo/engine.ts`, `resumePlan`), which simulates approvals.
5. Tests: two writes in one round, approve one and reject the other; exactly one note exists;
   the rejected call's `TOOL_RESULT` says so.

**Done when** a mixed decision writes only the approved call, and the timeline shows one
approved and one rejected `TOOL_CALL`.

## 2. Idempotency as a per-tool policy (small, about a day)

**Today:** the key is `(run, tool, arguments)` (`tools/base.py`, `idempotency_key`). A run that
legitimately wants the same note twice gets one. That is the right default for notes and the
wrong one for, say, "append a log line".

1. Add `dedupe: "content" | "call"` to `ToolSpec`.
2. For `"call"`, derive the key from the run id and the tool call id. The id is stable across
   replay and restart because the model's message that carries it is checkpointed before `act`
   runs.
3. Pass the call id from `act` into `ToolExecutor.execute`.
4. Keep `record_note` on `"content"`. In ADR-0008, state the rule: `"content"` when a repeat
   with the same arguments is almost certainly a retry; `"call"` when repeats are meaningful.
5. Tests: with `"call"`, two separate calls with the same arguments write twice; a replay of one
   call writes once; `"content"` keeps its current tests.

**Done when** both policies have tests and the ADR names the rule.

## 3. Cancel that reaches any replica (medium, two to three days)

**Today:** `cancel_run` cancels the asyncio task in the process that holds it. With two runtime
replicas, a cancel that lands on the other one only works for waiting runs (those live in
Postgres); a running run on the other replica keeps running. Also, a run whose process dies
mid-step stays `RUNNING` in the gateway until someone looks.

1. Add a `run_control` table: run id, owner id, `cancel_requested`, reason, heartbeat time.
2. On start and resume the engine writes its owner id and refreshes the heartbeat while the
   stream is open.
3. `cancel_run`: if the task is local, cancel it as now. Otherwise set `cancel_requested` and
   publish `control.<run_id>.cancel` on the bus (the bus abstraction already exists;
   `packages/bus`).
4. Every runtime subscribes to `control.#` and cancels the task if it owns that run.
5. Safety net: the engine checks `cancel_requested` between graph steps, so a missed bus
   message still stops the run at the next node.
6. Second win from the heartbeat: the gateway marks a run `FAILED` ("runtime died mid-run")
   when its owner's heartbeat is older than a threshold, instead of leaving it `RUNNING`.
7. Tests: two engines sharing a bus and a checkpointer; cancel sent to the one that does not
   own the run. Add a smoke scenario with `--scale agent-runtime=2`.

**Done when** cancel through either replica stops the run within one step, and a killed
replica's runs stop showing `RUNNING`.

## 4. Authentication, tenants and who-approved (large, about a week)

**Today:** anyone who can reach the gateway can start, approve, cancel and ingest, and the
approver is recorded as the literal string `"dashboard"`.

1. **API keys first.** An `ApiKey` table in Prisma (hashed key, tenant id, role) with a
   migration. A Nest guard on every route and the same check in the Socket.IO handshake.
2. **Tenant on data.** `tenantId` on `Run` (migration), filtered in every query. Use the tenant
   as the knowledge namespace: the proto's ingest and search already take `namespace`.
3. **Roles.** `viewer` (read), `operator` (start, cancel, ingest), `approver` (approve).
   Enforced in the guard.
4. **Who approved.** The gateway puts the caller's identity in the resume payload; the runtime
   records it on the note and in the `TOOL_CALL` event, replacing `"dashboard"`.
5. **Tool permissions.** `allowed_roles` per `ToolSpec`, so approving a given tool can require
   a given role. `GET /tools` reports it.
6. **Gateway to runtime.** A shared-secret gRPC metadata header, checked by the runtime, so the
   runtime only accepts calls that came through the gateway.
7. **Dashboard.** A key entry screen stored in session storage; sent on REST and the socket.
   Server components fetch from the gateway too (`GATEWAY_INTERNAL_URL`), so the key must also
   be forwarded from the request to those fetches, not only used in the browser.
8. **Later, not now:** OIDC/JWT behind the same guard; the guard interface does not change.

**Done when** tenant A cannot see, approve or search tenant B's runs and documents, a `viewer`
key gets 403 on approve, and every write names its approver.

## 5. A golden set you can trust (medium, first pass two to three days, then ongoing)

**Today:** 34 questions over 19 of this repository's own documents
(`evals/golden_retrieval.json`). It ranks embedding models reliably at the gaps observed
(0.68 against 0.94 hit@5); it cannot tell a 0.02 change from noise, and it says nothing about a
customer's corpus.

1. **Grow to 150+ questions.** Generate candidates per chunk with a model, then review each
   by hand; keep only questions you would accept from a user. The review is the work.
2. **Label at chunk level** as well as document level, so a chunking change is measurable.
3. **Categories:** paraphrase, keyword lookup, multi-document, unanswerable. Report per
   category; the unanswerable set is what calibrates the relevance floor.
4. **Confidence intervals** (bootstrap over questions) in the report, so a small change is not
   mistaken for a real one.
5. **Use it to decide the next retrieval work:** hybrid keyword plus vector search, then a
   reranker. Each stays only if the numbers move outside the interval.
6. **A task-level suite for the engineer agent:** 20 to 30 tasks with the expected tools, the
   expected number, and whether a write should be requested. Record success, tokens and latency
   per model. This is "measure task success, cost and latency" for the tool loop.
7. Gate CI on the offline parts (the hash baseline, as now); run the model parts on demand and
   commit the dated report (as now).

**Done when** the report shows per-category scores with intervals, and every model or chunking
change comes with a before/after table.

## Done since: lead and specialist agents

Built ahead of items 1 to 3 as a single-process design, in
[ADR-0010](adr/0010-lead-specialist-model-roles-and-safe-continue.md): one task per graph step,
specialists with private context packets, a revisioned compare-and-set board in the graph
state, model roles with fallback and prices, a cost cap, and continue-from-checkpoint. What
the original plan below still adds: child runs with their own threads (needed once
specialists run their own tool loops), and cancel that cascades across replicas (item 3).

### The original plan

A lead agent that delegates bounded tasks to specialists with private contexts and shared,
revisioned state. The shape: delegation is a tool (`delegate(agent, task)`) that starts a child
run with its own thread id, so its context is private by construction and its events carry the
parent id. The child returns a typed result. Shared state is a revisioned store both can read,
which the notes and knowledge base already are in a simple form; add a version per write.
Cancel and budget cascade from parent to child, which is why this needs 2 (call-scoped keys) and
3 (cancel that reaches the child's process) first.

## Not on this list, on purpose

- An MCP adapter for tools owned by other teams: additive, because a `ToolSpec` is a name, a
  JSON Schema and a handler. Do it when there is a second team.
- Token streaming to the dashboard, dollar budgets from a per-model pricing table, generated
  TypeScript types from the proto: useful, none of them removes a limit.
