"""Prepared workflows: known engineering operations as scripts, so they need no planning model.

A workflow is a reviewed JSON file (`agentmesh_runtime/workflows/*.json`, plus `WORKFLOWS_DIR`):
a name, how to recognise a goal it applies to, the parameters it needs, a task template in the
same typed `Plan` format the lead model produces, and optionally a report template.

The lead agent's `route` step decides, cheapest first, who makes the plan:

1. **script** (free). The goal is recognised by a workflow's `match` patterns and the
   admission gate (agents/admission.py, ADR-0012) reads every parameter from the text with
   the workflow's own regular expressions. No model is called.
2. **script-router** (one call to a small model). No workflow recognises the goal, or one does
   and the gate's only objection is a parameter it could not read: the `router` role, a cheap
   "filter" model, names a workflow and proposes parameter values, which pass the same gate.
3. **model** (one call to the lead model). Nothing recognises the goal and the router (if on)
   picks nothing: the frontier model plans from scratch.

A candidate the gate does not admit is not executed, not template-reported and not passed to
the lead model: the run ends with the gate's reason (`abstain`).

Whatever the route, the result is the same `Plan`, executed, verified and traced the same way,
and the route taken is recorded on the run. A workflow never runs unreviewed code: its tasks
are data, and formulas go through the same restricted calculator as every other formula.

Scripts are added by people. Compiling a verified model-made plan into a candidate script, and
promoting it only after human sign-off, is the next step (docs/adr/0011) and is not built.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from string import Template
from typing import Any, NamedTuple

from pydantic import BaseModel, Field, field_validator

from .contracts import KEY_RE, Plan

log = logging.getLogger(__name__)

BUILTIN_DIR = Path(__file__).resolve().parents[1] / "workflows"
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


# Engine rule (ADR-0012): a unit match is invalid when the unit continues, i.e. it is followed
# by "^", a digit, a superscript or another "/". So "kN/m" never matches inside "kN/m^2",
# "mm" never inside "mm3", "m" never inside "m/s". It is appended to every parameter pattern
# (whose unit is at the end, or followed by required whitespace) and to every unit spelling.
UNIT_GUARD = r"(?![\^/\d¹²³⁴⁵⁶⁷⁸⁹⁰])"
# A unit spelling also must not run into a letter or "*" ("m" in "mm", "kN*m").
_UNIT_END = UNIT_GUARD + r"(?![\w*])"


class Occurrence(NamedTuple):
    """A value read from the goal: the matched text is goal[start:end], the number starts at
    `number_at`. The number's position identifies it: one number grounds at most one parameter."""

    value: float
    start: int
    end: int
    number_at: int


class Parameter(BaseModel):
    name: str
    description: str = Field(max_length=200)
    unit: str = Field(default="", max_length=24)
    # Regular expressions; every match of every pattern is read. `NUM` stands for a number.
    patterns: list[str] = Field(default_factory=list)
    # Spellings of the declared unit, and only that unit ("m", "metres"; never "mm"). A router
    # value is grounded by a number written next to one of them. There is no unit conversion.
    unit_aliases: list[str] = Field(default_factory=list)
    # Words that name this parameter ("Z", "section modulus"). When the text has several
    # numbers in the unit, those in a clause with a label are the candidates.
    labels: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not KEY_RE.match(value):
            raise ValueError("parameter names are snake_case")
        return value

    @field_validator("patterns", "unit_aliases", "labels")
    @classmethod
    def _regexes(cls, value: list[str]) -> list[str]:
        for pattern in value:
            re.compile(pattern.replace("NUM", f"({_NUMBER})"))
        return value

    def occurrences(self, goal: str) -> list[Occurrence]:
        """Every value the parameter's own patterns read, not just the first."""
        found = []
        for pattern in self.patterns:
            regex = pattern.replace("NUM", f"({_NUMBER})") + UNIT_GUARD
            for m in re.finditer(regex, goal, flags=re.IGNORECASE):
                index = next((i for i, g in enumerate(m.groups(), 1) if g is not None), None)
                if index is not None:
                    found.append(Occurrence(float(m.group(index)), m.start(), m.end(), m.start(index)))
        return found

    def unit_occurrences(self, goal: str) -> list[Occurrence]:
        """Every number written in this parameter's declared unit (any declared spelling)."""
        aliases = self.unit_aliases or ([re.escape(self.unit)] if self.unit else [])
        if not aliases:
            return []
        regex = rf"(?<![\w.])({_NUMBER})\s*(?:{'|'.join(aliases)}){_UNIT_END}"
        return [
            Occurrence(float(m.group(1)), m.start(), m.end(), m.start(1))
            for m in re.finditer(regex, goal, flags=re.IGNORECASE)
        ]


class Rule(BaseModel):
    """One reviewed phrase of an admission block: an id for the trace, and a regular expression."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")
    pattern: str

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, value: str) -> str:
        re.compile(value)
        return value


class AdmissionRules(BaseModel):
    """When a recognised goal may run this workflow (agents/admission.py, ADR-0012).

    `requires` and `provides` are the positive evidence: every required condition stated and
    not negated, and at least one result this workflow computes asked for. `conflicts` and
    `other_outputs` are closed lists of known rivals: any mention abstains.
    """

    requires: list[Rule] = Field(min_length=1)
    conflicts: list[Rule] = Field(default_factory=list)
    provides: list[Rule] = Field(min_length=1)
    other_outputs: list[Rule] = Field(default_factory=list)


class Verdict(BaseModel):
    """Optional pass/fail line of a templated report: board value `key` against a limit."""

    key: str
    max: float
    passes: str
    fails: str


class Workflow(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,47}$")
    version: int = Field(ge=1)
    description: str = Field(min_length=10, max_length=300)
    # Every pattern must be found in the goal for a deterministic match.
    match: list[str] = Field(min_length=1)
    parameters: list[Parameter] = Field(min_length=1)
    # Task templates: `$param` is replaced by the parameter's value, `{key}` refers to the board.
    tasks: list[dict[str, Any]] = Field(min_length=1)
    # Report lines; `{key}` is replaced by the board value with unit and revision. With a
    # report template (and a passing verification) the run needs no reporting model either.
    report: list[str] = Field(default_factory=list)
    verdict: Verdict | None = None
    # Required: a workflow without an admission block is refused at load.
    admission: AdmissionRules

    def recognises(self, goal: str) -> bool:
        """A candidate, not a decision: whether it may run is the admission gate's call."""
        return all(re.search(p, goal, flags=re.IGNORECASE) for p in self.match)

    def instantiate(self, goal: str, params: dict[str, float]) -> Plan:
        """The typed plan for these parameter values. Raises if the result is not a valid plan."""
        missing = [p.name for p in self.parameters if not isinstance(params.get(p.name), int | float)]
        if missing:
            raise ValueError(f"workflow {self.name}: no numeric value for {missing}")
        numbers = {name: f"({float(value)!r})" for name, value in params.items()}
        texts = {name: f"{float(value):g}" for name, value in params.items()}
        tasks = []
        for template in self.tasks:
            task = dict(template)
            if task.get("expression"):
                task["expression"] = Template(task["expression"]).substitute(numbers)
            task["instruction"] = Template(task["instruction"]).substitute(texts)
            tasks.append(task)
        return Plan.model_validate({"goal": re.sub(r"\s+", " ", goal).strip()[:600], "tasks": tasks})

    def catalog_entry(self) -> dict[str, Any]:
        return {
            "workflow": self.name,
            "description": self.description,
            "params": {p.name: f"{p.description} [{p.unit}]" for p in self.parameters},
        }

    def stamp(self, params: dict[str, float], admission: dict[str, Any]) -> dict[str, Any]:
        """What the run records about the script it used, including the gate's decision."""
        return {
            "name": self.name,
            "version": self.version,
            "params": params,
            "report": list(self.report),
            "verdict": self.verdict.model_dump() if self.verdict else None,
            "admission": admission,
        }


class RouterDecision(BaseModel):
    """What the router (filter) model must return."""

    workflow: str | None = None
    params: dict[str, float] = Field(default_factory=dict)


class WorkflowLibrary:
    def __init__(self, workflows: list[Workflow] | None = None) -> None:
        self._by_name = {w.name: w for w in workflows or []}

    @classmethod
    def load(cls, *dirs: Path | str | None) -> WorkflowLibrary:
        workflows: list[Workflow] = []
        for directory in dirs:
            if not directory or not Path(directory).is_dir():
                continue
            for path in sorted(Path(directory).glob("*.json")):
                try:
                    workflow = Workflow.model_validate(json.loads(path.read_text(encoding="utf-8")))
                    # A script that cannot produce a valid plan is rejected at load, not at run time.
                    workflow.instantiate("self-check", {p.name: 1.0 for p in workflow.parameters})
                except Exception as exc:  # noqa: BLE001 - one bad file must not stop the runtime
                    log.error("workflow %s was not loaded: %s", path.name, exc)
                    continue
                workflows.append(workflow)
        return cls(workflows)

    def names(self) -> list[str]:
        return list(self._by_name)

    def get(self, name: str | None) -> Workflow | None:
        return self._by_name.get(name or "")

    def catalog(self) -> list[dict[str, Any]]:
        return [w.catalog_entry() for w in self._by_name.values()]

    def recognise(self, goal: str) -> list[Workflow]:
        """Every workflow whose `match` patterns all occur in the goal: candidates for the gate."""
        return [w for w in self._by_name.values() if w.recognises(goal)]


def render_report(stamp: dict[str, Any], board: dict[str, Any], verification: dict[str, Any]) -> str | None:
    """A workflow's templated report from the board, or None when it cannot be rendered."""
    lines = stamp.get("report") or []
    if not lines or not verification.get("ok"):
        return None
    # Second lock: no templated report for a workflow the admission gate did not admit.
    if (stamp.get("admission") or {}).get("decision") != "eligible":
        return None
    entries = board.get("entries", {})

    def cite(match: re.Match[str]) -> str:
        key = match.group(1)
        entry = entries[key]  # KeyError -> not renderable, handled below
        value = entry["value"]
        return f"{value['value']:.6g} {value.get('unit') or ''}".strip() + f" [{key} rev {entry['rev']}]"

    try:
        text = [re.sub(r"\{([a-z][a-z0-9_]*)\}", cite, line) for line in lines]
        verdict = stamp.get("verdict")
        if verdict:
            number = entries[verdict["key"]]["value"]["value"]
            text.append(verdict["passes"] if number <= verdict["max"] else verdict["fails"])
    except (KeyError, TypeError, ValueError):
        return None
    checks = (
        f"{verification.get('pass', 0)} formula check(s) re-evaluated, {verification.get('fail', 0)} failed"
    )
    text.append(
        f"Prepared workflow {stamp['name']} v{stamp['version']}; {checks}. "
        "This report is the workflow's template filled from the board, not written by a model."
    )
    return "\n".join(text)
