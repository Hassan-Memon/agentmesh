# ADR-0012: Admission boundary for prepared workflows

- Status: accepted
- Date: 2026-12-01

## Context

ADR-0011 runs a prepared workflow when its `match` patterns occur in the goal and every
parameter can be read, or when the router model names it. Neither checks that the goal asks
for *that* calculation: a negated or conflicting support, two candidate spans, or a different
requested result ran the beam template and reported "passes in bending" with no model call.
Router values were never checked against the text. See `docs/evals/admission/before.md`.

## Decision

One gate, `admit(workflow, goal, source, proposed)` in `agents/admission.py`. It reads only
the goal text and the workflow's reviewed `admission` block (JSON). The source is recorded
but never consulted. Eligible only if every check finds positive evidence:

| Check | Rule |
| --- | --- |
| conflict | no `conflicts` phrase occurs, negated or not (the main defence) |
| condition | every `requires` phrase occurs and no occurrence is negated (short cue list; a second line, not grammar) |
| request | a `provides` phrase occurs un-negated; no `other_outputs` phrase occurs |
| parameter | one distinct value across all matches, no hedge in its clause, positive; a router value must equal it, or, if the patterns read nothing, equal the single number written in a declared spelling of the parameter's own unit in a clause naming the parameter when it declares labels (no fallback). One number in the text backs at most one parameter. No unit conversion. Engine rule for every pattern and spelling: a unit followed by `^`, a digit, a superscript or `/` is not a match (`kN/m` never inside `kN/m^2`, `mm` never inside `mm3`) |

**Placement.** In the lead's `route` step, after a candidate exists and before
`instantiate`: a regex candidate (`script`) and a router pick (`script-router`) are both
admitted there. Two recognised workflows abstain (`workflow_ambiguous`).

**Abstain** goes to the `abstain` node and ends the run with a deterministic explanation:
no plan, no execution, no template, no lead or reporter model. It is final, with one
exception: with `LEAD_ROUTER=model`, a script-route abstain whose *only* failing checks are
`parameter_missing` is offered to the router, whose pick then passes the full gate. In
`deterministic` mode nothing is forwarded.

**Second lock.** `render_report` refuses a stamp without `admission.decision == "eligible"`.
A workflow file without an `admission` block is refused at load.

**Recorded** on the route `LOG` event, in `output.admission` (final) and
`output.admissions` (script decision, then router decision).

## Reason codes

In precedence order; `code` is the first failing one, and `checks` lists all of them:
`workflow_ambiguous`, `condition_conflict`, `condition_negated`, `condition_missing`,
`request_out_of_scope`, `request_missing`, `parameter_ambiguous`, `parameter_missing`,
`parameter_ungrounded`, `parameter_invalid`. Eligible decisions carry `eligible`.

The guarantee, its limits after red-team review, and the release answer are in
[docs/evals/admission/NOTE.md](../evals/admission/NOTE.md).
