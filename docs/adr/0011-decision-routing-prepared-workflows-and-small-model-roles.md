# ADR-0011: Decision routing: prepared workflows, a router model, and small-model roles

- Status: accepted
- Date: 2026-11-30

## Context and problem statement

ADR-0010 gave the lead agent two roles and sent formulas to the calculator. Measured on the
task suite with Groq models, that left the cost in the wrong place: the large model made 23 of
26 calls and used 18,240 of 20,375 tokens, because it planned every goal and also wrote every
report. Two things were wrong with that:

1. **Known operations still paid for planning.** "Bending check of a simply supported beam" is
   the same three formulas every time. Planning it with a frontier model each time buys nothing.
2. **The large model did small-model work.** Writing a report from an already verified board
   is transcription, not reasoning.

The runtime should decide, per goal, the cheapest way to get a correct plan, and use the large
model only for what needs it.

## Decision drivers

- A known operation should need no inference; when routing needs a model, a small one.
- A script must not be a second, weaker execution path: same typed plan, same calculator, same
  verification, same trace.
- A wrong routing decision must fail safe, never run a workflow with guessed inputs.
- Scripts are reviewed artefacts. Nothing is promoted to "known" automatically.

## Considered options

- **A plan cache keyed on the goal text.** Free on an exact repeat, useless on any rewording,
  and it would replay a model-made plan nobody reviewed. Not chosen.
- **Embedding similarity to pick a workflow.** Picks a neighbour, but cannot extract
  parameters, and "similar" is not "the same calculation". Not chosen as the decision maker.
- **Reviewed workflow scripts, matched deterministically first, then by a small router model,
  then the lead model.** Chosen.

## Decision outcome

**Prepared workflows** (`agents/workflows.py`, `agentmesh_runtime/workflows/*.json`, plus
`WORKFLOWS_DIR`). A workflow is data: patterns that recognise a goal, parameters with the
regular expressions that read them, a task template in the same `Plan` format the lead model
produces, and optionally a report template with a pass/fail rule. A script that cannot produce
a valid plan is rejected when the runtime loads it. Three ship: beam bending check, thin-wall
hoop stress, Euler buckling load.

**The `route` step** decides who plans, cheapest first (`LEAD_ROUTER`):

| Route | When | Cost of the plan |
| --- | --- | --- |
| `script` | The goal matches a workflow's patterns and every parameter is read from the text | none |
| `script-router` | No exact match; the small `router` model picks a workflow and extracts its parameters (`LEAD_ROUTER=model`) | one small-model call |
| `model` | Nothing applies | one large-model call |

The router's answer is validated (`RouterDecision`): an unknown workflow, a missing or
non-numeric parameter, or a reply that is not the contract all mean "nothing applies", and the
lead model plans. The route, the workflow name and version and the extracted parameters are
recorded on the run and in a `LOG` event.

**Templated reports.** A script run whose verification passed is reported from the workflow's
template, with board revisions cited. Such a run makes no model call at all. If a check failed,
or there is no template, the report goes to a model, because a failure needs explaining.

**Roles.** `router` and `reporter` join `lead` and `specialist`. Both default to the
specialist's model chain: the large model plans, the small model does everything else. Each is
one environment variable (`MODEL_ROUTER`, `MODEL_REPORTER`).

**Claude on Microsoft Foundry.** Provider `anthropic-foundry` uses the same native adapter
through the SDK's Foundry client (`ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY`);
the model id is the deployment name. It is priced with the first-party profiles, which is how
Foundry bills Claude. OpenAI models on Azure work through the existing OpenAI-compatible
provider (`OPENINFER_BASE_URL`). Where a model is bought is a configuration value.

**Formulas are checked when the plan is validated.** Each formula is evaluated once with board
references replaced by 1.0; a syntax error or unknown name fails validation, which gives the
model its one repair attempt with the calculator's message. Before, a bad formula surfaced only
when its task ran.

## Results (2026-11-30, [report](../evals/tasks-report.md))

Same 11 tasks, same two Groq models (`gpt-oss-120b` large, `gpt-oss-20b` small), same code.

| | A: large model plans and reports, no routing | B: routed, small model reports |
| --- | --- | --- |
| Passed | 11/11 | 11/11 |
| Plans by script / router / large model | 0 / 0 / 11 | 3 / 1 / 7 |
| Large-model calls | 23 | 8 |
| Large-model tokens | 18,240 | 6,074 (-67%) |
| All tokens | 20,375 | 17,219 |
| Tasks with no model call at all | 0 | 3 |
| p50 latency | 4.05 s | 2.80 s |

One run per configuration: these are measurements, not a benchmark with error bars. The
direction (large-model work down by about two thirds at the same pass rate) is large; the
exact figures will move run to run. No dollar figures are given because this repository has no
verified price profile for Groq; the token counts by model are the cost evidence.

What the runs found:

- **A grader defect, not a model defect.** The large model first "failed" the paraphrased beam
  task: it gave the moment in N*mm rather than kN*m and no utilization ratio, and correctly
  concluded the beam is inadequate. The task demanded numbers the goal never asked for. It now
  requires only the bending stress. Found by reading the trace, not the score.
- **A second plan-syntax slip.** `gpt-oss-120b` once wrote `{2.5}**2 * {12}`, numbers in the
  braces meant for board references. The run failed safe (verification failed, the report said
  the calculation could not be completed). After Gemini's bare key (ADR-0010) this was the
  second defect of one class, so the fix is for the class: formulas are checked at validation.
- Results are graded from saved traces (`eval_tasks.py --rescore`), so changing the suite or
  the grader does not mean paying for the model calls again.

## Consequences

- Good: known operations cost nothing and are still verified and traced like any other run.
- Good: the large model is used for planning unknown goals only; each role is one variable.
- Good: adding a known operation is adding a reviewed JSON file, not code.
- Bad: with `LEAD_ROUTER=model`, a goal that matches no workflow pays one extra small call.
  That is why the default is `deterministic`.
- Bad: regular expressions are brittle by nature. That is accepted: a miss costs a model call,
  never a wrong answer, and the router model covers rewordings.

## Known limitations

- A router model can pick the wrong workflow for a goal that only resembles it. Verification
  checks the arithmetic, not whether the right formula was chosen. The decision is in the
  trace; routing accuracy needs its own labelled evaluation before `model` is a default.
- Scripts are written and reviewed by people. Compiling a verified model-made plan into a
  *candidate* script, and promoting it only after human sign-off, is the next step. Nothing is
  promoted automatically.
- Workflows cover `calc` tasks well. A script with `research` or `analysis` tasks still calls
  the specialist model for them.
- The Foundry provider is exercised by unit tests on client construction and request mapping,
  not by a live call (no Azure resource in this environment).
