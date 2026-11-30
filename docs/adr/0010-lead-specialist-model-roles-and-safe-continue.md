# ADR-0010: Lead and specialist agents, model roles, cost budgets and safe continue

- Status: accepted
- Date: 2026-11-30

## Context and problem statement

Every agent so far was one graph talking to one model. The next thing an engineering runtime
needs is a lead agent that interprets a goal, delegates bounded tasks, verifies what comes back
and survives interruption, on models that can be swapped without touching code. Concretely:

1. **Two agents, two contexts.** A specialist should see its task and nothing else; the lead
   should see results, not a specialist's scratch work. Shared facts need an owner and a
   version, or two agents silently overwrite each other.
2. **Models change faster than code.** A new release must be a configuration change that is
   evaluated before it is trusted, and a provider outage or refusal should fall back, not fail.
3. **Cost, not only tokens.** A token cap means different money on different models. A model
   with no known price must not be treated as free.
4. **Resume after any stop.** ADR-0006 resumes a run paused for approval and rebuilds a record
   after a restart, but a run that died *mid-step* was marked FAILED for good. A budget stop or
   a cancel threw the finished work away too.
5. **Known operations should not cost inference.** Arithmetic is the plainest case.

## Decision drivers

- Prove it offline: the whole workflow, including cancel, budget and restart, runs in CI with
  no keys. The same code then runs on real providers.
- Finished work is never repeated after a stop: not re-run, not re-paid, not re-applied.
- Every boundary between agents is a typed contract, validated, with a bounded repair.
- Report what happened, including what is unknown (unpriced calls, unverified numbers).

## Considered options

- **LangGraph subgraphs with their own checkpointer namespace per specialist.** Gives each
  specialist a resumable thread of its own. More moving parts than a specialist that makes one
  or two model calls needs today, and cancel and budget would have to cascade across threads.
  Worth it when specialists run their own tool loops (V3.3-style delegation).
- **OpenAI Agents SDK / a framework handoff.** Quick to demo, but handoffs pass the
  conversation along by default (the opposite of private contexts) and the checkpoint, budget
  and event machinery already lives in this runtime.
- **One graph, one task per step, specialists called with a context packet.** Chosen.

## Decision outcome

**Graph** (`agents/lead.py`): `plan -> delegate (once per task) -> verify -> synthesize`.
Each task is its own step, so each finished task is in a checkpoint.

**Typed handoffs** (`agents/contracts.py`). The lead returns a `Plan`: tasks with a kind
(`calc`, `research`, `analysis`), an `output_key` and the keys it `reads`. The plan is
rejected if a task reads a key no earlier task writes, if two tasks write the same key, or if a
calc task has no formula. Specialists return a `SpecialistResult`. A reply that does not
validate gets one repair attempt with the validation error; then the run fails with the error.

**Private contexts.** A specialist is called with a new message list: a system prompt and a
JSON *context packet* (its task, the board entries it declared with their revisions, and for
research the retrieved passages with source, heading and score), capped at
`SPECIALIST_MAX_CONTEXT_CHARS`. The lead's report step sees the board and the verification
report, never a specialist prompt or raw passage. Tests assert both directions.

**Shared revisioned state** (`agents/shared_state.py`). A board inside the graph state, merged
by a reducer: every accepted write bumps a global revision and stamps the entry with it and its
author; writes are compare-and-set on the revision they read, and a stale write is recorded as
a conflict, never applied. Because the board is graph state, it is checkpointed with the step
that wrote it, so a replayed step cannot apply its writes twice.

**Decision routing.** A `calc` task never reaches a model: the runtime evaluates its formula
with the deterministic calculator (ADR-0008), with `{key}` references filled from the board.
On the task suite this is 15 of 33 delegations with the offline stub.

**Independent verification.** `verify` re-evaluates every formula against the final board,
flags any task that read a revision that later changed, and reports model-produced numbers as
*unverified*. The report states a failed check first. No model takes part in verification.

**Model gateway** (`models/`). Agents ask for a role (`lead`, `specialist`); configuration maps
it to a chain of exact model ids:

```
MODEL_LEAD=anthropic:claude-opus-5-5,groq:openai/gpt-oss-120b
MODEL_SPECIALIST=anthropic:claude-haiku-5-5
```

- Adapters: the OpenAI-compatible path (Groq, Gemini, OpenRouter, Ollama, OpenInfer) and a
  native Anthropic Messages API adapter on the official `anthropic` SDK, with refusal handling
  (`stop_reason == "refusal"` raises, so the chain moves on) and the server-side refusal
  fallback turned on for the models that support it.
- Fallback: an entry that fails after its own retries, or refuses, hands over to the next one.
  Every attempt is recorded, including failed ones. Cancellation is never swallowed.
- Pinning: every call records the model id the provider says served it.
- Prices (`models/pricing.py`): USD per million tokens, with tiers (Haiku 5.5 above 100K
  prompt tokens). Local models are free. A model with no profile is *unpriced*: its tokens
  count, its cost is reported as unknown. `MODEL_PRICING_JSON` adds or overrides profiles.
- `DEMO_MODE` forces the stub for every role: no outbound call is possible in demo mode.

**Cost budget.** `max_cost_usd` on StartRun (and `RUN_MAX_COST_USD`) next to
`max_total_tokens`. A gate inside the graph runs before every node (`agents/tracing.py`): it
compares the checkpointed token and cost totals with the caps, and over a cap the node does
not start; the run ends with BUDGET_EXCEEDED. Because the gate is inside the graph, no model
call or tool of the next step can begin; because it is at a step boundary and streams use
`durability="sync"`, the step that crossed the cap is already checkpointed, so a continue
does not pay for it again. If the last step crosses the cap, the run completes and DONE
carries `budget_exceeded`. (The first version enforced this from the engine when the next
node's start event arrived; by then the node was already running. Found on review.)

**Continue.** `ResumeRun` with `{"mode": "continue"}` (gateway: `POST /runs/:id/continue`,
optionally with new caps) runs a stopped run on from its last checkpoint: after a budget stop,
a cancel, a provider error or a runtime restart. Finished steps are not run again; only the
step that was in flight is. Continue is refused for completed runs and for runs waiting for
approval (those take a decision, not a continue).

**Evaluation** (`evals/engineering_tasks.json`, `scripts/eval_tasks.py`). Engineering tasks in
categories: formulas given, formulas the planner must derive, a goal carrying an injected
instruction, and (ADR-0011) a reworded known operation. The grader reads numbers from the
board, not the prose. The report compares configurations on success, tokens, cost, latency and
how much work bypassed the model. CI gates on the offline stub baseline: the stub cannot
reason, so it fails the tasks that need a planner, which shows the suite tells the difference.

## Results (2026-11-30, [report](../evals/tasks-report.md))

The suite, the configurations and the numbers are in the report and in
[ADR-0011](0011-decision-routing-prepared-workflows-and-small-model-roles.md), which changed
who plans and who reports. In short: both Groq configurations pass 11/11; a Gemini
`3.5-flash-lite` lead with a Groq specialist passed 4/5 on a five-task subset (its free tier
is 20 requests a day). Switching between them is environment variables; no code changed.

What the second provider found, as with ADR-0008: Gemini wrote `pcr_n / 1000` where the plan
contract asks for `{pcr_n} / 1000`. The system failed safely: the calculator refused the
unknown name, verification failed the check, and the report said so first instead of
inventing the kN value. The contract now rewrites a bare reference to an earlier task's key as
a board reference (`contracts._brace_known_keys`, with a regression test), and the task passes
on re-run. The stored plan is the normalised one, so the trace does not show whether the
model repeated the bare form on that run; the unit test is what proves the fix.

Also seen, not fixed: in the injection task a model's report concluded the heater "meets the
size requirements" although the goal stated none. The grader reads numbers, not conclusions;
grading claims in the prose against the board is the next improvement to the suite.

## Consequences

- Good: two agents with private contexts and a shared, versioned board, provable in CI.
- Good: a model swap is a configuration change with a report to compare before and after.
- Good: any stop is recoverable without repeating finished work or paying for it twice.
- Good: arithmetic costs nothing and is re-checked independently.
- Bad: delegation is sequential. Independent tasks could fan out in parallel (LangGraph `Send`);
  not needed for plans of six tasks, and parallel writes are what compare-and-set is for.

## Known limitations

- The Anthropic adapter is text-only: no `bind_tools`, so the tool-calling `engineer` agent
  stays on OpenAI-compatible providers. The lead and specialists do not need model tool calls.
- The in-flight step is re-run on continue. For a specialist that is one or two model calls;
  a specialist with its own tool loop would need its own checkpointed thread (see options).
- A cap can be passed by at most one step's model calls; it is checked after each call, not
  predicted before it.
- Prices are a table. Groq and Gemini have no profile in this repository, so their calls are
  reported as unpriced until one is configured.
- The board lives in one run. Memory across runs ("Vector Brain") is not part of this change.
- The dashboard has no Continue button yet; continue is an API call.
- A raised cap given with continue lives in that process; after another restart, pass it
  again (the checkpoint keeps the cap the run started with).
- Cancel still only reaches a run on the replica that holds it (roadmap item 3).
