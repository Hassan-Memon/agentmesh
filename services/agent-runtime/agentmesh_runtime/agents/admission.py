"""The admission gate for prepared workflows (ADR-0012).

A workflow that *recognises* a goal is only a candidate. Before it may be instantiated,
executed or template-reported, `admit()` must return `eligible`. Both routes converge here: a
regex candidate (`script`) and a router-model pick (`script-router`) get the same checks, and
the checks read only the goal text and the workflow's reviewed `admission` block. The router's
answer can name a workflow and propose values; it cannot supply evidence. Every proposed value
must be found again in the text.

Fail closed: eligible only when every check finds positive evidence.

* conflict   no phrase from the workflow's `conflicts` list occurs, negated or not;
* condition  every `requires` phrase occurs, and no occurrence is negated;
* request    a `provides` phrase occurs un-negated, and no `other_outputs` phrase occurs;
* parameter  per parameter, exactly one distinct value in the text, with no hedge in its
             clause; a router value must equal it, or, if the workflow's patterns read
             nothing, equal the single number written in the parameter's declared unit, in
             a clause naming the parameter when it declares labels. One number in the text
             backs at most one parameter.

The negation and hedge lists are deliberately short. The conflict list is the main defence
against a different situation; negation is a second line, not grammar. This is not a
natural-language parser, and ADR-0012 says what it does not catch.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from .workflows import _NUMBER as NUMBER
from .workflows import Parameter, Rule, Workflow

# The fixed reason codes, in precedence order: `code` is the first failing one.
REASON_CODES = (
    "workflow_ambiguous",
    "condition_conflict",
    "condition_negated",
    "condition_missing",
    "request_out_of_scope",
    "request_missing",
    "parameter_ambiguous",
    "parameter_missing",
    "parameter_ungrounded",
    "parameter_invalid",
)

NEGATION = re.compile(r"\b(?:not|no|never|without|instead of|rather than|ignor(?:e|ing))\b|n't\b", re.I)
HEDGE = re.compile(
    r"\b(?:or|either|approx(?:imately)?|roughly|around|about|circa|between|maybe|possibly|perhaps"
    r"|tbc|tbd|unconfirmed|(?:not yet|not|to be) confirmed)\b|~|±|\+/-",
    re.I,
)
# Sentence ends (negation scope) and clause ends (hedge scope). "." only before a space or the
# end, so "8.0e6" stays one number.
_SENTENCE = re.compile(r"[;:!?\n]|\.(?=\s|$)")
_CLAUSE = re.compile(r"[,;:!?\n]|\.(?=\s|$)")


class Check(BaseModel):
    check: str  # conflict | condition | request | parameter:<name>
    ok: bool
    code: str | None = None
    detail: str = ""
    evidence: list[str] = Field(default_factory=list)


class Admission(BaseModel):
    decision: Literal["eligible", "abstain"]
    code: str  # "eligible" or one of REASON_CODES
    detail: str
    source: Literal["script", "script-router"]
    workflow: str | None
    params: dict[str, float] = Field(default_factory=dict)
    checks: list[Check] = Field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return self.decision == "eligible"

    def forwardable(self) -> bool:
        """Only a parameter the regex could not read may be offered to the router.

        Any other failing check is evidence in the text against the workflow, and a second
        source of parameter values cannot change it.
        """
        failing = [c for c in self.checks if not c.ok]
        return (
            self.decision == "abstain"
            and self.source == "script"
            and bool(failing)
            and all(c.code == "parameter_missing" for c in failing)
        )


def _scope(goal: str, start: int, end: int, breaks: re.Pattern[str]) -> tuple[int, int]:
    lo = max((m.end() for m in breaks.finditer(goal, 0, start)), default=0)
    nxt = breaks.search(goal, end)
    return lo, nxt.start() if nxt else len(goal)


def _negated(goal: str, match: re.Match[str]) -> bool:
    lo, _ = _scope(goal, match.start(), match.end(), _SENTENCE)
    return bool(NEGATION.search(goal, lo, match.start()))


def _hedge(goal: str, start: int, end: int) -> str | None:
    lo, hi = _scope(goal, start, end, _CLAUSE)
    hedge = HEDGE.search(goal, lo, hi)
    return f"{hedge.group(0)!r} in {goal[lo:hi].strip()!r}" if hedge else None


def _hits(rules: list[Rule], goal: str) -> list[tuple[str, re.Match[str]]]:
    return [(r.id, m) for r in rules for m in re.finditer(r.pattern, goal, flags=re.IGNORECASE)]


def _distinct(values: list[float]) -> list[float]:
    out: list[float] = []
    for v in values:
        if not any(math.isclose(v, o, rel_tol=1e-9) for o in out):
            out.append(v)
    return out


def _fmt(values: list[float]) -> str:
    return ", ".join(f"{v:g}" for v in values)


# ------------------------------------------------------------------------------- checks


def _conflict(workflow: Workflow, goal: str) -> Check:
    hits = _hits(workflow.admission.conflicts, goal)
    if hits:
        return Check(
            check="conflict",
            ok=False,
            code="condition_conflict",
            detail="the goal states a condition this workflow does not cover: "
            + ", ".join(f"{rid} ({m.group(0)!r})" for rid, m in hits),
            evidence=[m.group(0) for _, m in hits],
        )
    return Check(check="conflict", ok=True, detail="no conflicting condition mentioned")


def _condition(workflow: Workflow, goal: str) -> Check:
    evidence, negated, missing = [], [], []
    for rule in workflow.admission.requires:
        found = list(re.finditer(rule.pattern, goal, flags=re.IGNORECASE))
        if not found:
            missing.append(rule.id)
        for m in found:
            (negated if _negated(goal, m) else evidence).append(f"{rule.id}: {m.group(0)!r}")
    if negated:
        return Check(
            check="condition",
            ok=False,
            code="condition_negated",
            detail="a required condition is negated: " + "; ".join(negated),
            evidence=negated,
        )
    if missing:
        return Check(
            check="condition",
            ok=False,
            code="condition_missing",
            detail="required condition not stated: " + ", ".join(missing),
        )
    return Check(check="condition", ok=True, detail="required conditions stated", evidence=evidence)


def _request(workflow: Workflow, goal: str) -> Check:
    other = _hits(workflow.admission.other_outputs, goal)
    if other:
        return Check(
            check="request",
            ok=False,
            code="request_out_of_scope",
            detail="the goal asks for a result this workflow does not compute: "
            + ", ".join(f"{rid} ({m.group(0)!r})" for rid, m in other),
            evidence=[m.group(0) for _, m in other],
        )
    asked = [
        f"{rid}: {m.group(0)!r}"
        for rid, m in _hits(workflow.admission.provides, goal)
        if not _negated(goal, m)
    ]
    if not asked:
        return Check(
            check="request",
            ok=False,
            code="request_missing",
            detail="the goal does not ask for a result this workflow computes",
        )
    return Check(check="request", ok=True, detail="asks for a result this workflow computes", evidence=asked)


def _parameter(
    parameter: Parameter, goal: str, source: str, proposed: dict[str, Any]
) -> tuple[Check, float | None, set[int]]:
    """The check for one parameter, its value, and the positions of the numbers that back it."""
    name, unit = parameter.name, parameter.unit
    check = f"parameter:{name}"

    def fail(code: str, detail: str, evidence: list[str] | None = None) -> tuple[Check, None, set[int]]:
        return (
            Check(check=check, ok=False, code=code, detail=f"{name}: {detail}", evidence=evidence or []),
            None,
            set(),
        )

    occurrences = parameter.occurrences(goal)
    texts = [goal[o.start : o.end] for o in occurrences]
    values = _distinct([o.value for o in occurrences])
    if len(values) > 1:
        return fail(
            "parameter_ambiguous", f"{len(values)} distinct values in the text ({_fmt(values)})", texts
        )
    hedges = [h for o in occurrences if (h := _hedge(goal, o.start, o.end))]
    if hedges:
        return fail("parameter_ambiguous", f"the value is qualified: {hedges[0]}", texts)

    if source == "script":
        if not values:
            return fail(
                "parameter_missing", f"no value read from the text ({parameter.description} [{unit}])"
            )
        value, evidence, backing = values[0], texts, {o.number_at for o in occurrences}
    else:
        raw = proposed.get(name)
        if not isinstance(raw, int | float) or isinstance(raw, bool) or not math.isfinite(raw):
            return fail("parameter_missing", "the router gave no numeric value")
        value = float(raw)
        if values:
            if not math.isclose(value, values[0], rel_tol=1e-9):
                return fail(
                    "parameter_ungrounded",
                    f"router value {value:g} disagrees with the text ({texts[0]!r})",
                    texts,
                )
            evidence, backing = texts, {o.number_at for o in occurrences}
        else:
            pool = parameter.unit_occurrences(goal)
            if parameter.labels:
                # A parameter that declares labels is grounded only by a number in a clause that
                # names it. No fallback to "any number in the unit".
                pool = [
                    o
                    for o in pool
                    if any(
                        re.search(
                            label, goal[slice(*_scope(goal, o.start, o.end, _CLAUSE))], flags=re.IGNORECASE
                        )
                        for label in parameter.labels
                    )
                ]
            in_unit = _distinct([o.value for o in pool])
            pool_texts = [goal[o.start : o.end] for o in pool]
            if not in_unit:
                where = " in a clause that names it" if parameter.labels else ""
                return fail(
                    "parameter_ungrounded", f"router value {value:g}: no number in {unit}{where} in the text"
                )
            if len(in_unit) > 1:
                return fail(
                    "parameter_ambiguous",
                    f"several numbers in {unit} in the text ({_fmt(in_unit)})",
                    pool_texts,
                )
            hedges = [h for o in pool if (h := _hedge(goal, o.start, o.end))]
            if hedges:
                return fail("parameter_ambiguous", f"the value is qualified: {hedges[0]}", pool_texts)
            if not math.isclose(value, in_unit[0], rel_tol=1e-9):
                return fail(
                    "parameter_ungrounded",
                    f"router value {value:g} is not the number in {unit} in the text ({pool_texts[0]!r})",
                    pool_texts,
                )
            evidence, backing = pool_texts, {o.number_at for o in pool}

    if not value > 0:
        return fail("parameter_invalid", f"value {value:g} is not positive", evidence)
    ok = Check(check=check, ok=True, detail=f"{name} = {value:g} {unit}", evidence=evidence)
    return ok, value, backing


# ------------------------------------------------------------------------------- the gate


def admit(
    workflow: Workflow,
    goal: str,
    source: Literal["script", "script-router"],
    proposed: dict[str, Any] | None = None,
) -> Admission:
    """The gate's decision for running `workflow` on `goal`. Reads only the text and the rules."""
    checks = [_conflict(workflow, goal), _condition(workflow, goal), _request(workflow, goal)]
    params: dict[str, float] = {}
    backed_by: dict[int, list[str]] = {}  # number position in the goal -> parameters it backs
    for parameter in workflow.parameters:
        check, value, backing = _parameter(parameter, goal, source, proposed or {})
        checks.append(check)
        if value is not None:
            params[parameter.name] = value
        for at in backing:
            backed_by.setdefault(at, []).append(parameter.name)
    # One number in the text grounds at most one parameter.
    for at, names in backed_by.items():
        if len(names) < 2:
            continue
        number = re.match(NUMBER, goal[at:])
        shown = number.group(0) if number else goal[at : at + 12]
        for i, check in enumerate(checks):
            name = check.check.removeprefix("parameter:")
            if check.ok and name in names:
                others = ", ".join(n for n in names if n != name)
                checks[i] = Check(
                    check=check.check,
                    ok=False,
                    code="parameter_ungrounded",
                    detail=f"{name}: the number {shown!r} in the text also backs {others}",
                    evidence=check.evidence,
                )
                params.pop(name, None)
    failing = sorted((c for c in checks if not c.ok), key=lambda c: REASON_CODES.index(c.code or ""))
    if failing:
        first = failing[0].code
        return Admission(
            decision="abstain",
            code=first or "",
            detail="; ".join(c.detail for c in failing if c.code == first),
            source=source,
            workflow=workflow.name,
            params=params,
            checks=checks,
        )
    return Admission(
        decision="eligible",
        code="eligible",
        detail="every check found positive evidence in the goal text",
        source=source,
        workflow=workflow.name,
        params=params,
        checks=checks,
    )


def ambiguous(workflows: list[Workflow]) -> Admission:
    names = [w.name for w in workflows]
    return Admission(
        decision="abstain",
        code="workflow_ambiguous",
        detail="more than one prepared workflow recognises the goal: " + ", ".join(names),
        source="script",
        workflow=None,
    )


def explain(admission: dict[str, Any], workflow: Workflow | None) -> str:
    """The deterministic answer of a run that abstained: what was not done, why, what would help."""
    name = admission.get("workflow") or "(none chosen)"
    code, detail = admission.get("code", ""), admission.get("detail", "")
    lines = [f"Not computed with the prepared workflow {name}: {detail} [{code}]."]
    if workflow is not None:
        lines.append(f"That workflow covers only: {workflow.description}")
    if code == "parameter_missing" and workflow is not None:
        have = admission.get("params") or {}
        needed = [f"{p.description} [{p.unit}]" for p in workflow.parameters if p.name not in have]
        lines.append("To run it, state: " + "; ".join(needed) + ".")
    elif code in ("parameter_ambiguous", "parameter_ungrounded", "parameter_invalid"):
        lines.append("To run it, state one confirmed value per parameter, in the parameter's unit.")
    else:
        lines.append("A different support, load or result needs a separately planned calculation.")
    lines.append("The prepared workflow was not executed and no report was templated from it.")
    return "\n".join(lines)
