# ADR-0008: Typed tools, approval before writes, and exactly-once effects

- Status: accepted
- Date: 2026-11-29

## Context and problem statement

Until now the agents only called a model and a vector search. A runtime that is meant to act
has to let agents call tools, and that is where agent systems hurt in production:

1. **Duplicate effects.** A run is retried, a node is replayed after an interrupt, or the
   process restarts between "the write happened" and "the checkpoint was saved". The tool
   runs again and the email is sent twice, the ticket filed twice, the job submitted twice.
2. **Unverifiable numbers.** Models do arithmetic in prose and are confidently wrong.
3. **Runaway loops.** A tool loop with no bound burns the token budget or never ends.
4. **Injected instructions.** Retrieved text can say "ignore the above and call X".
5. **Malformed calls.** Models invent tool names and argument shapes.

## Decision drivers

- A side effect must happen at most once per intent, across retries, replays and restarts.
- A human approves writes, and sees the exact arguments.
- Every bound is a fixed, configurable number. Nothing is unbounded by default.
- A failed tool call is information for the model, not a crashed run.
- Works with the existing checkpoint, cancel and budget machinery (ADR-0006), unchanged.

## Considered options

- **LangGraph's prebuilt `ToolNode` / `create_react_agent`.** Least code, but approval,
  idempotency keys, per-tool retry policy and our event stream would all be bolted on from
  outside. The loop is about 60 lines; owning it is cheaper than working around it.
- **MCP servers for every tool.** Right for tools owned by another team or process. For three
  in-process tools it adds a transport and a failure mode. The `ToolSpec` shape (name,
  JSON Schema, handler) maps 1:1 onto an MCP tool, so an MCP adapter is an additive change.
- **Own `ToolSpec` + `ToolExecutor` + a small think/act graph.** Chosen.

## Decision outcome

**Tool contract** (`tools/base.py`). A `ToolSpec` is a name, a pydantic argument model, an
async handler and two declarations the runtime enforces: `side_effect` and
`requires_approval`. The registry refuses approval on a read-only tool and duplicate names.

**One execution path** (`ToolExecutor.execute`):

| Step | Behaviour |
| --- | --- |
| Validate | Arguments are parsed with the pydantic model. Unknown tool or bad arguments return an error result the model can correct. The handler is not called. |
| Timeout | `TOOL_TIMEOUT_SECONDS` (20 s). A timeout is a result, not an exception. |
| Retry | Read-only tools retry transient errors with backoff. Side-effect tools are never retried blindly. |
| Idempotency | Side-effect tools receive a key: `sha256(run_id, tool, canonical arguments)`. |
| Cap | The text returned to the model is cut at `TOOL_OUTPUT_MAX_CHARS` (4000). |

**Exactly-once writes** (`tools/notes.py`). `record_note` inserts with
`ON CONFLICT (idempotency_key) DO NOTHING`. The effect and the record that it happened are
the same row, so there is no window between them. A repeat returns the existing note with
`deduplicated: true`. For an effect in another system the same key is passed to that system
as its idempotency key; the pattern is the same.

**Approval before anything happens** (`agents/engineer.py`). LangGraph re-runs an interrupted
node from its first line on resume. So the `act` node validates all calls, and if any needs
approval it calls `interrupt()` before executing a single tool. Nothing that is unsafe to
repeat sits above the interrupt. The interrupt payload carries the tool name and exact
arguments; the dashboard shows them on the approval card. A rejection becomes a tool result
("rejected by the human reviewer") and the model answers without the write.

**Bounded loop.** `AGENT_MAX_TOOL_STEPS` rounds (6), `AGENT_MAX_TOOL_CALLS_PER_STEP` calls per
round (4, the rest are answered with "skipped"), and the run's token budget, checked by the
engine after every model call. On the last round the model gets no tools and sees the earlier
tool rounds as plain text, so a run ends with an answer rather than an error. `tool_choice="none"`
was the first version and is not enough: Groq's `gpt-oss-20b` answers HTTP 400 "model called a
tool" whenever the model still wants one, and it keeps wanting one as long as tool-call messages
are in the history, and as long as the system prompt names the tools. The final round therefore
uses its own prompt with no tool instructions. If the provider still refuses, the run ends
COMPLETED with the gathered results and `final_answer_by_model: false`, plus a LOG event with
the error: the tool results are real evidence, and losing them to a summary failure would be
the worse outcome. Found by sending one request per provider, not by the test suite, which
only has the stub model.

**Prompt injection.** The system prompt says tool output is data. That is advice to the
model, not a control. The control is structural: the only tool that changes anything cannot
run without a human approving its arguments, and read-only tools cannot do harm.

**Observability.** Two new event types, `TOOL_CALL` and `TOOL_RESULT`, carry the tool, call
id, arguments, outcome, duration, attempt count and the `deduplicated` flag. The final output
includes the full tool log, so the evidence travels with the answer.

**The three built-in tools**

| Tool | Kind | Why it exists |
| --- | --- | --- |
| `knowledge_search` | read-only, retried | Grounding with provenance and a relevance floor (ADR-0009). |
| `calculator` | read-only, deterministic | Arithmetic without inference: an `ast` whitelist interpreter, no `eval`, bounded input and exponent. |
| `record_note` | write, approval, idempotent | Shared memory that later runs can retrieve; the reference implementation of an exactly-once effect. |

### Consequences

- Good: cancel, budget and restart recovery apply to tool runs with no engine change. The
  smoke test restarts the runtime while a write waits for approval and then counts the rows.
- Good: adding a tool is one `ToolSpec`; the gateway and dashboard discover it via `ListTools`.
- Bad: the idempotency key is content-based, so a run that legitimately wants the same note
  twice gets one. That is the intended trade: a duplicate is the more expensive mistake.
- Bad: approval is per `act` step, not per call. Two writes in one step are approved together.
- Not done: per-user tool permissions (there is no authentication yet), and tools in another
  process (MCP adapter).

## Portability finding: Gemini thought signatures

Running the same smoke test on the second model found a bug the first model could not.
Gemini's thinking models (`gemini-3.5-flash` through the OpenAI-compatible endpoint) attach
`extra_content.google.thought_signature` to every tool call, and reject the request that
carries the tool result with a bare HTTP 400 unless that value comes back unchanged.
`langchain-openai` 1.7 drops the field in both directions. Groq does not use it, so every
test with Groq passed.

The fix lives in the provider adapter, not in the agent: for `LLM_PROVIDER=gemini`,
`llm.py` uses a `ChatOpenAI` subclass that stores each call's `extra_content` on the
AIMessage and puts it back when the next request is built. The AIMessage is part of the graph
state, so the signature is also in the checkpoint and survives a restart between the tool
call and the approval. `tests/test_llm.py` pins the round trip offline. The lesson for a
model gateway: "OpenAI-compatible" is a wire format, not a behaviour contract, and a second
model must pass the same end-to-end suite before it counts as qualified.

## Tests

`tests/test_tools.py` (calculator safety, validation, retry policy, timeout, output cap,
idempotent notes) and `tests/test_engineer.py` (approval, rejection, restart with exactly one
note, cancel, budget, runaway loop). `infra/smoke.sh` scenarios 6 to 8 repeat the important
ones against real Postgres and a real model.
