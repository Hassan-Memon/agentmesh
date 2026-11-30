"""Typed handoffs between the lead agent and its specialists.

The lead's plan and every specialist's answer cross an agent boundary, so both are validated
against a schema instead of being trusted as free text. A model that produces something that
does not validate gets one repair attempt with the validation error; after that the run fails
with the error, rather than guessing what was meant.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
# `{key}` placeholders in a calc expression refer to values already on the shared board.
PLACEHOLDER_RE = re.compile(r"\{([a-z][a-z0-9_]{0,47})\}")


class Task(BaseModel):
    id: str = Field(pattern=r"^t[0-9]{1,2}$")
    # calc: a formula the runtime evaluates exactly (no model call).
    # research: look facts up in the knowledge base and summarise them.
    # analysis: reasoning over values already on the board.
    kind: Literal["calc", "research", "analysis"]
    instruction: str = Field(min_length=3, max_length=600)
    expression: str | None = Field(default=None, max_length=300)
    unit: str = Field(default="", max_length=24)
    output_key: str
    reads: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("output_key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not KEY_RE.match(value):
            raise ValueError("output_key must be snake_case, start with a letter, at most 48 characters")
        return value

    @model_validator(mode="after")
    def _calc_needs_expression(self) -> Task:
        if self.kind == "calc" and not (self.expression or "").strip():
            raise ValueError(f"task {self.id}: a calc task needs an expression")
        if self.expression:
            # `{2.5}` is a number in board-reference braces (seen from gpt-oss-120b): unambiguous.
            self.expression = _BRACED_NUMBER_RE.sub(lambda m: f"({m.group(1)})", self.expression)
            # A calc task reads exactly the keys it references.
            for name in PLACEHOLDER_RE.findall(self.expression):
                if name not in self.reads:
                    self.reads.append(name)
        return self


class Plan(BaseModel):
    goal: str = Field(min_length=3, max_length=600)
    tasks: list[Task] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Plan:
        ids = [t.id for t in self.tasks]
        if len(set(ids)) != len(ids):
            raise ValueError("task ids must be unique")
        keys = [t.output_key for t in self.tasks]
        if len(set(keys)) != len(keys):
            raise ValueError("each task must write a different output_key")
        produced: set[str] = set()
        for task in self.tasks:
            if task.expression:
                task.expression = _brace_known_keys(task.expression, produced)
                for name in PLACEHOLDER_RE.findall(task.expression):
                    if name not in task.reads:
                        task.reads.append(name)
            if task.kind == "calc":
                problem = formula_problem(task.expression or "")
                if problem:
                    raise ValueError(
                        f"task {task.id}: the expression cannot be evaluated ({problem}). Use numbers, "
                        "operators, the listed functions and {key} references to earlier tasks only"
                    )
            missing = [k for k in task.reads if k not in produced]
            if missing:
                raise ValueError(f"task {task.id} reads {missing} before any earlier task writes them")
            produced.add(task.output_key)
        return self


_BRACED_NUMBER_RE = re.compile(r"\{\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*\}")
# Calculator errors that depend on the values, not on how the formula is written.
_VALUE_ERRORS = ("division by zero", "math error", "result is", "exponent too large")


def formula_problem(expression: str) -> str:
    """Why a formula can never be evaluated, or "" if it is well formed.

    The formula is evaluated once with every board reference replaced by 1.0. A syntax error or
    an unknown name is a defect of the plan and is reported here, at validation, where the
    model still has its repair attempt; before this check it surfaced only when the task ran.
    Errors that depend on the real values (division by zero, overflow) are not plan defects.
    """
    from ..tools.base import ToolError
    from ..tools.calculator import evaluate

    try:
        evaluate(PLACEHOLDER_RE.sub("(1.0)", expression))
    except ToolError as exc:
        message = str(exc)
        return "" if message.startswith(_VALUE_ERRORS) else message
    return ""


def _brace_known_keys(expression: str, produced: set[str]) -> str:
    """Write a bare reference to an earlier task's key as {key}.

    Models sometimes write `pcr_n / 1000` instead of `{pcr_n} / 1000` (seen with
    gemini-3.5-flash-lite in the task suite). When the name is an output key of an earlier task
    the meaning is unambiguous, so the contract normalises it instead of failing the task.
    Calculator names (pi, e, sqrt, ...) are never rewritten.
    """
    from ..tools.calculator import _CONSTANTS, _FUNCTIONS

    for key in sorted(produced, key=len, reverse=True):
        if key in _CONSTANTS or key in _FUNCTIONS:
            continue
        expression = re.sub(rf"(?<![{{\w]){re.escape(key)}(?![}}\w])", "{" + key + "}", expression)
    return expression


class SpecialistResult(BaseModel):
    summary: str = Field(min_length=1, max_length=1500)
    value: float | None = None
    unit: str = Field(default="", max_length=24)
    sources: list[str] = Field(default_factory=list, max_length=10)
