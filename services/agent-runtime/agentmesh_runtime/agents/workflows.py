"""Prepared workflows: known engineering operations as scripts, so they need no planning model.

A workflow is a reviewed JSON file (`agentmesh_runtime/workflows/*.json`, plus `WORKFLOWS_DIR`):
a name, how to recognise a goal it applies to, the parameters it needs, a task template in the
same typed `Plan` format the lead model produces, and optionally a report template.

The lead agent's `route` step decides, cheapest first, who makes the plan:

1. **script** (free). The goal matches a workflow's patterns and every parameter can be read
   from the text with the workflow's own regular expressions. No model is called.
2. **script-router** (one call to a small model). No deterministic match, so the `router` role,
   a cheap "filter" model, is shown the catalog and either names a workflow and extracts its
   parameters, or says none applies. Its answer is validated: unknown workflow, missing or
   non-numeric parameter -> treated as "none applies".
3. **model** (one call to the lead model). The frontier model plans from scratch.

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
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .contracts import KEY_RE, Plan

log = logging.getLogger(__name__)

BUILTIN_DIR = Path(__file__).resolve().parents[1] / "workflows"
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


class Parameter(BaseModel):
    name: str
    description: str = Field(max_length=200)
    unit: str = Field(default="", max_length=24)
    # Regular expressions tried in order; the first capture group that matches is the value.
    # `NUM` in a pattern stands for a number.
    patterns: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not KEY_RE.match(value):
            raise ValueError("parameter names are snake_case")
        return value

    def extract(self, goal: str) -> float | None:
        for pattern in self.patterns:
            match = re.search(pattern.replace("NUM", f"({_NUMBER})"), goal, flags=re.IGNORECASE)
            if match:
                value = next((g for g in match.groups() if g is not None), None)
                if value is not None:
                    return float(value)
        return None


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

    def recognises(self, goal: str) -> bool:
        return all(re.search(p, goal, flags=re.IGNORECASE) for p in self.match)

    def extract(self, goal: str) -> dict[str, float] | None:
        values = {p.name: p.extract(goal) for p in self.parameters}
        return None if any(v is None for v in values.values()) else values  # type: ignore[return-value]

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

    def stamp(self, params: dict[str, float]) -> dict[str, Any]:
        """What the run records about the script it used."""
        return {
            "name": self.name,
            "version": self.version,
            "params": params,
            "report": list(self.report),
            "verdict": self.verdict.model_dump() if self.verdict else None,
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

    def match(self, goal: str) -> tuple[Workflow, dict[str, float]] | None:
        """Deterministic match: recognised, and every parameter readable from the text."""
        for workflow in self._by_name.values():
            if workflow.recognises(goal):
                params = workflow.extract(goal)
                if params is not None:
                    return workflow, params
        return None


def render_report(stamp: dict[str, Any], board: dict[str, Any], verification: dict[str, Any]) -> str | None:
    """A workflow's templated report from the board, or None when it cannot be rendered."""
    lines = stamp.get("report") or []
    if not lines or not verification.get("ok"):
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
