"""Typed tools and the one executor every tool call goes through.

A tool is a `ToolSpec`: a name, a pydantic model for its arguments, an async handler, and
two declarations the runtime enforces rather than trusts the model with:

* `side_effect`      the tool changes something outside the run (a write, a message, a job).
* `requires_approval` a human must approve the call before it executes.

`ToolExecutor.execute` is the single path from "the model asked for X" to "X happened":

1. Arguments are validated against the schema. A bad call is returned to the model as an
   error it can correct; it never reaches the handler and never crashes the run.
2. The handler runs under a timeout.
3. Read-only tools are retried on transient errors. Side-effect tools are never retried
   blindly: they receive an idempotency key and are responsible for exactly-once behaviour
   (see notes.py), so a retry, a replayed node or a resumed run cannot repeat the effect.
4. The result fed back to the model is capped in size.

The executor returns a `ToolResult` either way. Failures are data, not exceptions, because a
tool that fails is a normal event in an agent loop, and the model should see it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

if TYPE_CHECKING:
    from ..config import Settings
    from ..memory.knowledge import KnowledgeService
    from .notes import NotesStore

log = logging.getLogger(__name__)


class ToolError(Exception):
    """The call cannot succeed as asked (bad expression, limit exceeded). Not retried."""


class TransientToolError(Exception):
    """A dependency hiccup (network, lock timeout). Retried for read-only tools."""


@dataclass(slots=True)
class ToolContext:
    """What a handler may touch. Built per run by the agent; tools get nothing else."""

    run_id: str
    settings: Settings
    knowledge: KnowledgeService
    notes: NotesStore
    # Set by the executor for side-effect tools: stable for (run, tool, arguments).
    idempotency_key: str = ""


Handler = Callable[[Any, ToolContext], Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler
    side_effect: bool = False
    requires_approval: bool = False
    # Extra attempts after the first, for read-only tools only.
    retries: int = 0

    def openai_schema(self) -> dict[str, Any]:
        """The function-calling schema sent to the model (OpenAI tools format)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _clean_schema(self.args_model.model_json_schema()),
            },
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "side_effect": self.side_effect,
            "requires_approval": self.requires_approval,
            "parameters": _clean_schema(self.args_model.model_json_schema()),
        }


def _clean_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop pydantic's `title` keys: they are noise to a model and some providers reject them."""
    if isinstance(schema, dict):
        return {
            k: _clean_schema(v) if isinstance(v, dict | list) else v
            for k, v in schema.items()
            if not (k == "title" and isinstance(v, str))
        }
    if isinstance(schema, list):
        return [_clean_schema(v) if isinstance(v, dict | list) else v for v in schema]  # type: ignore[return-value]
    return schema


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec] | None = None) -> None:
        self._specs: dict[str, ToolSpec] = {}
        for spec in specs or []:
            self.register(spec)

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._specs:
            raise ValueError(f"tool {spec.name!r} is already registered")
        if spec.requires_approval and not spec.side_effect:
            raise ValueError(f"tool {spec.name!r}: only side-effect tools need approval")
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def list(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def names(self) -> list[str]:
        return list(self._specs)

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [s.openai_schema() for s in self._specs.values()]


@dataclass(slots=True)
class ToolResult:
    tool: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    duration_ms: float = 0.0
    attempts: int = 0
    # True when a side-effect tool found its effect already applied and did nothing.
    deduplicated: bool = False

    def content(self, max_chars: int) -> str:
        """The text handed back to the model, capped so one result cannot flood the context."""
        body = {"ok": True, **self.data} if self.ok else {"ok": False, "error": self.error}
        text = json.dumps(body, default=str, ensure_ascii=False)
        if len(text) <= max_chars:
            return text
        return text[: max_chars - 60] + f"... [truncated, {len(text)} characters in total]"

    def summary(self, limit: int = 300) -> dict[str, Any]:
        """A small, wire-safe record of the call for events and the run's final output."""
        preview = json.dumps(self.data, default=str, ensure_ascii=False) if self.ok else self.error
        return {
            "tool": self.tool,
            "ok": self.ok,
            "duration_ms": self.duration_ms,
            "attempts": self.attempts,
            "deduplicated": self.deduplicated,
            "error": self.error,
            "preview": preview if len(preview) <= limit else preview[: limit - 3] + "...",
        }


def idempotency_key(run_id: str, tool: str, args: dict[str, Any]) -> str:
    """One key per intended effect: the same tool with the same arguments in the same run."""
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{run_id}\x1f{tool}\x1f{canonical}".encode()).hexdigest()[:40]


class ToolExecutor:
    def __init__(
        self, registry: ToolRegistry, *, timeout_seconds: float, backoff_seconds: float = 0.2
    ) -> None:
        self.registry = registry
        self.timeout_seconds = timeout_seconds
        self.backoff_seconds = backoff_seconds

    def validate(self, name: str, raw_args: Any) -> tuple[ToolSpec | None, BaseModel | None, str]:
        """(spec, parsed_args, error). Exactly one of parsed_args / error is set."""
        spec = self.registry.get(name)
        if spec is None:
            return None, None, f"unknown tool {name!r}; available: {self.registry.names()}"
        try:
            return spec, spec.args_model.model_validate(raw_args or {}), ""
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()
            )
            return spec, None, f"invalid arguments for {name}: {problems}"

    async def execute(self, name: str, raw_args: Any, ctx: ToolContext) -> ToolResult:
        started = time.perf_counter()
        spec, args, error = self.validate(name, raw_args)
        if spec is None or args is None:
            return ToolResult(name, ok=False, error=error)

        if spec.side_effect:
            ctx.idempotency_key = idempotency_key(ctx.run_id, name, args.model_dump(mode="json"))
        max_attempts = 1 if spec.side_effect else 1 + max(0, spec.retries)
        attempts = 0
        while True:
            attempts += 1
            try:
                data = await asyncio.wait_for(spec.handler(args, ctx), timeout=self.timeout_seconds)
                return ToolResult(
                    name,
                    ok=True,
                    data=data,
                    duration_ms=_elapsed_ms(started),
                    attempts=attempts,
                    deduplicated=bool(data.get("deduplicated")) if spec.side_effect else False,
                )
            except TimeoutError:
                error = f"{name} timed out after {self.timeout_seconds:g}s"
                retryable = True
            except TransientToolError as exc:
                error = f"{name} failed temporarily: {exc}"
                retryable = True
            except (ToolError, ValueError) as exc:
                error = str(exc)
                retryable = False
            except Exception as exc:  # noqa: BLE001 - a tool bug must not take the run down
                log.exception("tool %s raised", name)
                error = f"{name} failed: {exc}"
                retryable = False
            if not retryable or attempts >= max_attempts:
                return ToolResult(
                    name, ok=False, error=error, duration_ms=_elapsed_ms(started), attempts=attempts
                )
            await asyncio.sleep(self.backoff_seconds * 2 ** (attempts - 1))


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)
