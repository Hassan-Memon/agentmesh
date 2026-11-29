"""The tool layer on its own: calculator safety, executor guarantees, idempotent notes."""

from __future__ import annotations

import asyncio
import math

import pytest
from pydantic import BaseModel

from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.tools import (
    InMemoryNotesStore,
    ToolContext,
    ToolError,
    ToolExecutor,
    ToolRegistry,
    ToolSpec,
    TransientToolError,
    default_registry,
    idempotency_key,
)
from agentmesh_runtime.tools.calculator import evaluate, format_number


def ctx_for(runtime: Runtime, run_id: str = "run-1") -> ToolContext:
    deps = runtime.engine.deps
    return ToolContext(run_id=run_id, settings=deps.settings, knowledge=deps.knowledge, notes=deps.notes)


# ----------------------------------------------------------------- calculator


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("12.5 * (4 + 2) / 3", 25.0),
        ("2 ^ 10", 1024),  # ^ means power here, not XOR
        ("sqrt(3**2 + 4**2)", 5.0),
        ("5 * 12.5 * 4000**4 / (384 * 200000 * 8.33e6)", 5 * 12.5 * 4000**4 / (384 * 200000 * 8.33e6)),
        ("round(pi * 2, 3)", 6.283),
        ("-7 // 2", -4),
    ],
)
def test_calculator_evaluates_engineering_arithmetic(expression: str, expected: float) -> None:
    assert math.isclose(evaluate(expression), expected, rel_tol=1e-12)


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo hi')",  # no names, no attribute access, no arbitrary calls
        "(1).__class__",
        "[x for x in range(3)]",
        "'a' * 3",
        "open('x')",
        "9 ** 99999",  # exponent limit: cannot burn CPU
        "1 / 0",
        "2 +",
        "",
        "1 + " * 80 + "1",  # over the length limit
    ],
)
def test_calculator_rejects_anything_that_is_not_bounded_arithmetic(expression: str) -> None:
    with pytest.raises(ToolError):
        evaluate(expression)


def test_format_number_is_readable() -> None:
    assert format_number(25.0) == "25"
    assert format_number(1024) == "1024"
    assert format_number(1 / 3) == "0.3333333333"


# ----------------------------------------------------------------- executor


async def test_invalid_arguments_come_back_as_an_error_the_model_can_fix(runtime: Runtime) -> None:
    executor = runtime.engine.deps.executor
    result = await executor.execute("calculator", {"expr": "1+1"}, ctx_for(runtime))
    assert result.ok is False
    assert "invalid arguments for calculator" in result.error and "expression" in result.error
    unknown = await executor.execute("delete_everything", {}, ctx_for(runtime))
    assert unknown.ok is False and "unknown tool" in unknown.error


class _Args(BaseModel):
    pass


def _executor(handler, *, side_effect: bool = False, retries: int = 0, timeout: float = 5.0) -> ToolExecutor:
    spec = ToolSpec("probe", "test tool", _Args, handler, side_effect=side_effect, retries=retries)
    return ToolExecutor(ToolRegistry([spec]), timeout_seconds=timeout, backoff_seconds=0.001)


async def test_read_only_tool_is_retried_on_transient_errors(runtime: Runtime) -> None:
    attempts = 0

    async def flaky(args, ctx):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TransientToolError("connection reset")
        return {"value": 42}

    result = await _executor(flaky, retries=2).execute("probe", {}, ctx_for(runtime))
    assert result.ok is True and result.attempts == 3 and result.data == {"value": 42}


async def test_side_effect_tool_is_never_retried_blindly(runtime: Runtime) -> None:
    attempts = 0

    async def flaky_write(args, ctx):
        nonlocal attempts
        attempts += 1
        raise TransientToolError("did the write land or not?")

    result = await _executor(flaky_write, side_effect=True, retries=5).execute("probe", {}, ctx_for(runtime))
    assert result.ok is False and attempts == 1


async def test_tool_timeout_is_a_result_not_a_crash(runtime: Runtime) -> None:
    async def hangs(args, ctx):
        await asyncio.sleep(30)
        return {}

    result = await _executor(hangs, timeout=0.05).execute("probe", {}, ctx_for(runtime))
    assert result.ok is False and "timed out" in result.error


async def test_tool_output_fed_to_the_model_is_capped(runtime: Runtime) -> None:
    async def verbose(args, ctx):
        return {"blob": "x" * 50_000}

    result = await _executor(verbose).execute("probe", {}, ctx_for(runtime))
    content = result.content(max_chars=1000)
    assert len(content) <= 1000 and "truncated" in content
    assert len(result.summary()["preview"]) <= 300


def test_registry_refuses_approval_on_read_only_tools_and_duplicates() -> None:
    async def noop(args, ctx):
        return {}

    with pytest.raises(ValueError):
        ToolRegistry([ToolSpec("x", "d", _Args, noop, requires_approval=True)])
    with pytest.raises(ValueError):
        ToolRegistry([ToolSpec("x", "d", _Args, noop), ToolSpec("x", "d", _Args, noop)])


def test_default_registry_declares_which_tools_write() -> None:
    specs = {s.name: s for s in default_registry().list()}
    assert set(specs) == {"knowledge_search", "calculator", "record_note"}
    assert specs["record_note"].side_effect and specs["record_note"].requires_approval
    assert not specs["calculator"].side_effect and not specs["knowledge_search"].side_effect
    schema = specs["calculator"].openai_schema()["function"]
    assert schema["parameters"]["required"] == ["expression"]
    assert "title" not in schema["parameters"]


# ----------------------------------------------------------------- idempotent effects


def test_idempotency_key_is_stable_and_scoped() -> None:
    a = idempotency_key("run-1", "record_note", {"title": "t", "body": "b"})
    assert a == idempotency_key("run-1", "record_note", {"body": "b", "title": "t"})  # key order
    assert a != idempotency_key("run-2", "record_note", {"title": "t", "body": "b"})  # other run
    assert a != idempotency_key("run-1", "record_note", {"title": "t", "body": "changed"})


async def test_notes_store_writes_once_per_key() -> None:
    store = InMemoryNotesStore()
    first, created = await store.record("k1", "run-1", "Title", "Body")
    again, created_again = await store.record("k1", "run-1", "Title", "Body")
    assert created is True and created_again is False
    assert again.id == first.id and len(await store.list()) == 1


async def test_record_note_twice_in_one_run_writes_one_note(runtime: Runtime) -> None:
    executor = runtime.engine.deps.executor
    args = {"title": "Beam check", "body": "Deflection is 25 mm, inside the 30 mm limit."}
    first = await executor.execute("record_note", args, ctx_for(runtime))
    second = await executor.execute("record_note", args, ctx_for(runtime))  # a retry or a replayed node
    assert first.ok and first.data["created"] is True and first.deduplicated is False
    assert second.ok and second.deduplicated is True
    assert second.data["note_id"] == first.data["note_id"]
    assert len(await runtime.notes.list()) == 1
    # the note is part of shared memory: a later search finds it, with its source
    hits = await runtime.knowledge.search("beam deflection limit", k=3)
    assert any(h.metadata["source"] == first.data["source"] for h in hits)
    # and it was indexed once, not twice
    assert await runtime.memory.count_source("knowledge", first.data["source"]) == 1

    other_run = await executor.execute("record_note", args, ctx_for(runtime, "run-2"))
    assert other_run.data["created"] is True  # a different run is a different intent


async def test_knowledge_search_tool_returns_provenance_and_scores(runtime: Runtime) -> None:
    executor = runtime.engine.deps.executor
    result = await executor.execute(
        "knowledge_search", {"query": "human approval interrupt", "k": 2}, ctx_for(runtime)
    )
    assert result.ok and result.data["count"] == 2
    top = result.data["results"][0]
    assert top["title"] == "Human in the loop" and top["source"] == "seed://human-in-the-loop"
    assert 0 < top["score"] <= 1
    too_long = await executor.execute("knowledge_search", {"query": "x" * 600}, ctx_for(runtime))
    assert too_long.ok is False and "limit" in too_long.error
