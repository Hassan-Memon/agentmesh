# ADR-0006: Cancellation, token budgets and recovery after a runtime restart

- Status: accepted
- Date: 2026-11-29
- Deciders: Hassan Memon

## Context and problem statement

ADR-0005 made a paused run survive a restart: the LangGraph checkpoint is in Postgres and
the thread id is the run id. But the runtime also kept a per-process `RunStore` (status,
usage, sequence counter) and `ResumeRun` looked the run up there first. After a restart the
store was empty, so `ResumeRun` and `GetRun` answered `NOT_FOUND` even though the checkpoint
was intact. The durability claim was only true within one process.

Two more things were missing for an operator to trust the runtime with real work: a way to
stop a run that is doing the wrong thing, and a hard limit on how much it may spend.

## Decision drivers

- The checkpoint must be the source of truth; the in-memory store is a cache.
- Event sequence numbers must keep increasing across a restart, because the gateway's
  event log is unique on `(runId, seq)` and silently ignores duplicates.
- Cancelling must stop an in-flight model call, not just wait for the node to finish.
- A budget must stop the run before another model call is made, and say so in the trace.
- Retrying `POST /runs` (double click, flaky network, gateway retry) must not start a
  second run.
- None of this may add a new process, table or service to the demo stack.

## Considered options

### Recovery

1. Persist `RunRecord` in its own Postgres table written by the runtime.
2. Rebuild `RunRecord` from the LangGraph checkpoint on a store miss.
3. Make the gateway pass the agent name and status on every `ResumeRun`.

### Cancellation

1. Cooperative flag checked between graph nodes.
2. Cancel the asyncio task that drives `graph.astream`, and close the stream.
3. A `CancelRun` that only works while `WAITING_APPROVAL`.

### Budget

1. Count tokens in the gateway and refuse `approve` when over.
2. Sum `TOKEN_USAGE` in the run engine and raise inside the stream when over.

## Decision outcome

**Recovery: option 2.** `RunEngine.lookup()` checks the store, then `recover()` reads
`graph.aget_state(thread_id)`. The agent name, metadata and token cap are now part of
`AgentState`, so they are in every checkpoint and the right graph can be chosen. Pending
interrupts in `snapshot.tasks` mean `WAITING_APPROVAL`; a non-empty `snapshot.next` with
no interrupt means the process died mid-run, reported as `FAILED` with a reason; an
`output` means `COMPLETED` or `REJECTED`. The gateway passes `last_seq` (the highest seq in
its event log) on `ResumeRun`, so numbering continues exactly; without it the runtime
leaves a gap of 16 per graph step. Option 1 was rejected because it duplicates what the
checkpoint already holds and adds a second writer; option 3 because it moves truth into
the caller.

**Cancellation: option 2.** `cancel_run()` sets `cancel_requested` and cancels the task
recorded on the `RunRecord` by `_stream`. The stream wraps `graph.astream` in
`contextlib.aclosing`, so leaving the loop closes the LangGraph stream and its in-flight
node. `_stream` catches `CancelledError`, and if the cancel was requested (not a client
disconnect) it emits one `CANCELLED` event with the reason and the usage so far. A
`WAITING_APPROVAL` run has no task, so the engine finalises it directly and the event goes
to the bus. Terminal runs are a no-op, which makes the endpoint idempotent. Option 1 cannot
interrupt a slow model call; option 3 does not cover the case people actually need.

**Budget: option 2.** `max_total_tokens` on `StartRun` (default from
`RUN_MAX_TOTAL_TOKENS`, 0 = unlimited) is stored on the record and in the checkpoint.
After each `TOKEN_USAGE` event is yielded, the engine checks the running total and raises
`BudgetExceeded`; `aclosing` stops the graph, and a `BUDGET_EXCEEDED` event ends the run as
`FAILED` with the numbers in the payload. Option 1 only catches the resume path and knows
nothing about the current node.

**Idempotency: gateway-side key.** `POST /runs` honours an `Idempotency-Key` header, stored
in a unique column on `Run`. A repeat returns the first run; a race lost on the unique
index returns the winner. The dashboard sends a fresh UUID per submit.

### Consequences

Good:

- The restart demo is true: kill the runtime while a run waits, approve, it finishes.
- `GetRun` also recovers, so the gateway's `/health` and run pages work after a restart.
- Cancel, budget and retry are all visible in the trace as ordinary events.
- Nothing new to deploy; the free-tier stack is unchanged.

Bad:

- Checkpoints written before this change have no `agent` in state and cannot be recovered.
- A run cancelled mid-node cannot be resumed; the checkpoint is kept for inspection only.
- The budget is checked when a usage report arrives, so a node that makes several model
  calls can overshoot by one call. Per-call pre-checks belong in `ask()` later.
- `last_seq` is best-effort: if the gateway lost events, the fallback gap applies.

## Tests

`services/agent-runtime/tests/test_durability.py` (14 tests) covers resume after restart
with and without `last_seq`, lookup of waiting and completed runs, cancel while waiting,
cancel during a blocking model call, cancel idempotency, budget stop before the next node,
budget surviving a restart, and the settings default. `test_grpc_server.py` covers the
`CancelRun` RPC and budgets over the wire. `apps/gateway/src/runs/runs.service.spec.ts`
covers idempotency (hit, store, race, no key), cancel (waiting, running, terminal,
NOT_FOUND, other errors), `last_seq` passthrough and `BUDGET_EXCEEDED` mapping.
