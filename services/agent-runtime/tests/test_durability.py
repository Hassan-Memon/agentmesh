"""Restart recovery, cancellation and token budgets through the RunEngine.

All offline: stub model, in-memory bus and checkpointer. "Restart" means a second RunEngine
with an empty RunStore that shares the first engine's checkpointer, which is exactly what two
runtime processes sharing one Postgres look like.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult

from agentmesh_runtime.agents.registry import AgentDeps
from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.llm import StubChatModel
from agentmesh_runtime.runs.engine import RunEngine
from agentmesh_runtime.runs.store import RunStore

from .conftest import collect


def types(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


def restarted(runtime: Runtime) -> RunEngine:
    """A fresh engine that only shares the checkpointer: no in-memory run records at all."""
    engine = runtime.engine
    return RunEngine(engine.deps, engine.checkpointer, engine.bus, RunStore())


class SlowStub(StubChatModel):
    """Stub model whose async call blocks until cancelled, to simulate a long model call."""

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        await asyncio.sleep(30)
        return self._generate(messages, stop, None, **kwargs)


# ----------------------------------------------------------------- recovery


async def test_resume_after_runtime_restart(runtime: Runtime) -> None:
    first = await collect(runtime.engine.start_run("rs1", "reviewer", "Review me", {"tenant": "t1"}))
    assert first[-1]["type"] == "INTERRUPT"
    last_seq = first[-1]["seq"]

    engine2 = restarted(runtime)
    assert engine2.store.get("rs1") is None  # the new process has never heard of the run

    second = await collect(engine2.resume_run("rs1", approved=True, feedback="ok", last_seq=last_seq))
    assert types(second) == [
        "RESUMED",
        "NODE_STARTED",
        "NODE_FINISHED",
        "NODE_STARTED",
        "NODE_FINISHED",
        "DONE",
    ]
    assert second[-1]["payload"]["output"]["status"] == "approved"
    # numbering continues from what the gateway already persisted
    assert second[0]["seq"] == last_seq + 1
    record = engine2.store.require("rs1")
    assert record.recovered is True
    assert record.status == "COMPLETED"
    assert record.agent == "reviewer"
    assert record.metadata == {"tenant": "t1"}


async def test_lookup_rebuilds_waiting_record_from_checkpoint(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("rs2", "reviewer", "Review me"))
    engine2 = restarted(runtime)
    record = await engine2.lookup("rs2")
    assert record is not None
    assert record.status == "WAITING_APPROVAL"
    assert record.interrupt is not None and "question" in record.interrupt
    assert record.recovered is True


async def test_lookup_rebuilds_completed_record_from_checkpoint(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("rs3", "writer", "Topic"))
    record = await restarted(runtime).lookup("rs3")
    assert record is not None
    assert record.status == "COMPLETED"
    assert record.output and record.output.get("draft")


async def test_lookup_unknown_thread_is_none(runtime: Runtime) -> None:
    assert await restarted(runtime).lookup("never-started") is None
    with pytest.raises(KeyError):
        await collect(restarted(runtime).resume_run("never-started", approved=True))


async def test_recovery_without_last_seq_leaves_a_gap(runtime: Runtime) -> None:
    first = await collect(runtime.engine.start_run("rs4", "reviewer", "x"))
    second = await collect(restarted(runtime).resume_run("rs4", approved=True))
    assert second[0]["seq"] > first[-1]["seq"]


# ----------------------------------------------------------------- cancellation


async def test_cancel_waiting_run(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("c1", "reviewer", "x"))
    async with runtime.bus.subscribe("run.c1.cancelled") as sub:
        record = await runtime.engine.cancel_run("c1", reason="operator")
        env = await sub.get(timeout=1)
    assert record.status == "CANCELLED"
    assert record.interrupt is None
    assert env.payload["type"] == "CANCELLED"
    assert env.payload["payload"] == {"reason": "operator", "while": "waiting_approval"}
    with pytest.raises(ValueError):
        await collect(runtime.engine.resume_run("c1", approved=True))


async def test_cancel_is_idempotent_on_terminal_runs(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("c2", "writer", "x"))
    before = runtime.engine.store.require("c2").seq
    record = await runtime.engine.cancel_run("c2")
    assert record.status == "COMPLETED"
    assert record.seq == before  # no event emitted


async def test_cancel_running_run_stops_the_model_call(runtime: Runtime) -> None:
    engine = runtime.engine
    deps = AgentDeps(settings=engine.deps.settings, model=SlowStub(), memory=engine.deps.memory)
    slow = RunEngine(deps, engine.checkpointer, engine.bus, RunStore())

    events: list[dict] = []

    async def drive() -> None:
        async for e in slow.start_run("c3", "writer", "x"):
            events.append(e)

    task = asyncio.create_task(drive())
    # wait until the graph is inside the first (blocking) model call
    for _ in range(100):
        await asyncio.sleep(0.01)
        if any(e["type"] == "NODE_STARTED" for e in events):
            break
    record = await slow.cancel_run("c3", reason="too slow")
    assert record.cancel_requested is True
    await asyncio.wait_for(task, timeout=5)

    assert types(events) == ["RUN_STARTED", "NODE_STARTED", "CANCELLED"]
    assert events[-1]["payload"] == {"reason": "too slow", "while": "running", "resumable": True}
    assert record.status == "CANCELLED"
    assert record.task is None


async def test_cancel_unknown_run_raises(runtime: Runtime) -> None:
    with pytest.raises(KeyError):
        await runtime.engine.cancel_run("nope")


# ----------------------------------------------------------------- budgets


async def test_budget_exceeded_stops_before_next_node(runtime: Runtime) -> None:
    events = await collect(runtime.engine.start_run("b1", "writer", "x", max_total_tokens=1))
    # writer = outline -> draft. The first usage report already exceeds 1 token, so the
    # draft node never starts.
    assert types(events) == ["RUN_STARTED", "NODE_STARTED", "NODE_FINISHED", "TOKEN_USAGE", "BUDGET_EXCEEDED"]
    last = events[-1]
    assert last["payload"]["max_total_tokens"] == 1
    assert last["payload"]["total_tokens"] > 1
    assert "token budget exceeded" in last["payload"]["error"]
    record = runtime.engine.store.require("b1")
    assert record.status == "FAILED"
    assert record.task is None


async def test_budget_large_enough_does_not_interfere(runtime: Runtime) -> None:
    events = await collect(runtime.engine.start_run("b2", "writer", "x", max_total_tokens=1_000_000))
    assert events[-1]["type"] == "DONE"


async def test_budget_survives_restart_and_resume(runtime: Runtime) -> None:
    # reviewer: one model call before the interrupt, none after. Cap just above that usage
    # so the resumed half runs; then check the recovered record still carries the cap.
    first = await collect(runtime.engine.start_run("b3", "reviewer", "x", max_total_tokens=50_000))
    engine2 = restarted(runtime)
    await collect(engine2.resume_run("b3", approved=True, last_seq=first[-1]["seq"]))
    record = engine2.store.require("b3")
    assert record.max_total_tokens == 50_000
    assert record.usage["total_tokens"] > 0


async def test_default_budget_from_settings(runtime: Runtime) -> None:
    engine = runtime.engine
    settings = engine.deps.settings.model_copy(update={"run_max_total_tokens": 1})
    deps = AgentDeps(settings=settings, model=engine.deps.model, memory=engine.deps.memory)
    capped = RunEngine(deps, engine.checkpointer, engine.bus, RunStore())
    events = await collect(capped.start_run("b4", "writer", "x"))
    assert events[-1]["type"] == "BUDGET_EXCEEDED"
