# Admission boundary: guarantee, limits, release

```sh
cd services/agent-runtime && uv run pytest tests/test_admission.py -q && uv run python -m scripts.admission_trace --only-origin supplied --no-write
```

Offline (stub models, no network). Gate tests, then the six supplied cases in both routing
modes; writes nothing. Decision: [ADR-0012](../../adr/0012-admission-boundary-for-prepared-workflows.md).

| Supplied case | Mode | Should be | Before (`70c725b`) | After |
| --- | --- | --- | --- | --- |
| supported | det / model | eligible | script, template | script, `eligible` |
| changed-values | det | eligible | script, template | script, `eligible` |
| negated-support | det / model | abstain | **script, template: "passes"** | `condition_conflict` |
| two-spans | det / model | abstain | **script, template, span 4 m** | `parameter_ambiguous` |
| different-task | det / model | abstain | **script, template, bending** | `request_out_of_scope` |
| missing-parameter | det | abstain | lead model planned (3 calls) | `parameter_missing`, 0 calls |
| missing-parameter | model | abstain | **script-router, template, invented values** | `parameter_ungrounded` |

Det = router off (`LEAD_ROUTER=deterministic`); model = router on (`LEAD_ROUTER=model`).

**1. Guarantee.** A prepared workflow W is instantiated, executed or template-reported only if
`admit(W, goal)` returns `eligible`. W is chosen in one of two ways:
- script route: W is the only workflow whose `match` patterns all occur in the goal (two or
  more abstain as `workflow_ambiguous`);
- router route: W is the workflow the router named. The router is asked only when no workflow
  recognises the goal, or the recognised one failed on `parameter_missing` alone. So W need not
  be recognised.

Eligibility then requires all of the following in the goal text, whichever way W was chosen:
- no `conflicts` pattern of W occurs (negated or not);
- every `requires` pattern occurs and none is negated;
- a `provides` pattern occurs un-negated and no `other_outputs` pattern occurs;
- every parameter has exactly one distinct, unhedged, positive value. Script route: read by W's
  patterns. Router route: the router's value equals what W's patterns read, or, if they read
  nothing, the single number written in a declared spelling of the parameter's unit (in a
  clause naming the parameter if it declares labels);
- no number in the text backs two parameters.

A unit followed by `^`, a digit, a superscript or `/` is not a match.

Nothing else reaches W:
- `instantiate` runs only on an eligible decision (`route`; its only other caller is the
  load-time self-check, whose plan is discarded);
- an abstain goes to the `abstain` node and ends the run;
- `render_report` refuses a stamp without an eligible admission;
- a workflow file without an `admission` block is refused at load;
- `match`/`extract`, the old way to choose W without these checks, are removed.

The guarantee covers prepared workflows only. A goal for which no workflow is chosen (none
recognised and, with the router on, none named) is still planned by the lead model, as before.

**2. Both routes.** `admit` reads only the goal text and W's reviewed rules. The source
(`script` or `script-router`) is recorded but never consulted. A router value must equal the
value W's patterns read; if they read nothing, it must equal the single number written next to
a declared spelling of the parameter's own unit (no conversion), in a clause that names the
parameter when it declares labels. One number cannot back two parameters. So the router can propose a
workflow and values, but it cannot supply evidence. A router pick of the beam workflow for a
cantilever abstains just as a regex match does.

**3. Limits.** These red-team goals are still admitted: an unlisted rival output next to
"bending stress" (R5a fatigue life, R5b weld size); negation by tense ("previously assumed
simply supported, now cast monolithically", R4b); values belonging to another member (M2); and
a load restated with the same value, which counts once (M8, accepted because restating a value
is common in healthy goals).
The lists are closed; these are language-understanding limits, not bugs to patch word by word.

Failing closed also rejects healthy goals: "not a cantilever" (R6a), "deflection is not needed"
(R6c), "fixed load" (R6b), "500,000", "about the major axis", "4 m span", "built in 1990"
(M4-M7), and `paraphrased_beam` with the router off. All are recorded in `redteam-cases.json`;
a test fails if any starts passing without the file being updated.

**4. Cost.**
- Router off: a recognised goal with an unreadable parameter abstains with zero model calls.
- Router on: it costs one small router call before it can be admitted or abstain.
- No other abstain is forwarded, so it costs nothing.
- In production a `parameter_missing`-only abstain would fall back to the lead model; here it
  abstains without a provider call, by the brief.

**5. Does this gate alone qualify general routing for release? No.** It bounds false admissions
for reviewed workflows against listed conflicts. It does not measure routing quality on real
goals, and its closed lists are only as good as their review. Release would need:
- a labelled set of real goals with a measured false-admission rate (and false-abstain rate)
  per workflow, in both routing modes;
- human sign-off on each workflow's admission block, repeated whenever a list changes.
