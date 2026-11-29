"""The tool-using engineer agent through the RunEngine: the loop, approval, exactly-once
effects across a restart, and the three stop conditions (cancel, budget, step limit)."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agentmesh_runtime.agents.engineer import trim_tool_rounds
from agentmesh_runtime.agents.registry import AgentDeps
from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.llm import StubChatModel
from agentmesh_runtime.runs.engine import RunEngine
from agentmesh_runtime.runs.store import RunStore

from .conftest import collect

TASK = "A beam carries 12.5 * (4 + 2) / 3 kN. How does human in the loop work? Record a note of the result."


def types(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


def tools_called(events: list[dict]) -> list[str]:
    return [e["payload"]["tool"] for e in events if e["type"] == "TOOL_CALL"]


def restarted(runtime: Runtime) -> RunEngine:
    """A new process: empty run store, same checkpointer and the same durable stores."""
    engine = runtime.engine
    return RunEngine(engine.deps, engine.checkpointer, engine.bus, RunStore())


async def test_read_only_tools_run_without_approval_and_the_answer_cites_them(runtime: Runtime) -> None:
    events = await collect(
        runtime.engine.start_run("e0", "engineer", "What is 2 ^ 10 and how does the event bus work?")
    )
    assert types(events)[-1] == "DONE"
    assert "INTERRUPT" not in types(events)
    assert tools_called(events) == ["knowledge_search", "calculator"]
    results = {e["payload"]["tool"]: e["payload"] for e in events if e["type"] == "TOOL_RESULT"}
    assert results["calculator"]["ok"] and '"result": 1024' in results["calculator"]["preview"]
    output = events[-1]["payload"]["output"]
    assert "1024" in output["answer"]
    assert [c["tool"] for c in output["tool_calls"]] == ["knowledge_search", "calculator"]
    assert output["sources"] and output["sources"][0]["source"].startswith("seed://")
    assert output["tool_steps"] == 1
    # every event of the run is numbered without a gap
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))


async def test_a_write_pauses_for_approval_and_shows_the_exact_arguments(runtime: Runtime) -> None:
    first = await collect(runtime.engine.start_run("e1", "engineer", TASK))
    assert tools_called(first) == ["knowledge_search", "calculator"]
    assert first[-1]["type"] == "INTERRUPT" and first[-1]["node"] == "act"
    pending = first[-1]["payload"]
    assert pending["kind"] == "tool_approval"
    assert [c["name"] for c in pending["tool_calls"]] == ["record_note"]
    assert "25" in pending["tool_calls"][0]["args"]["body"]  # the human sees what will be written
    assert await runtime.notes.list() == []  # nothing was written before the decision

    second = await collect(runtime.engine.resume_run("e1", approved=True, feedback="ok"))
    assert tools_called(second) == ["record_note"]
    call = next(e for e in second if e["type"] == "TOOL_CALL")
    assert call["payload"]["side_effect"] is True and call["payload"]["approved"] is True
    assert second[-1]["type"] == "DONE"
    notes = await runtime.notes.list()
    assert len(notes) == 1 and notes[0].run_id == "e1"
    assert notes[0].id in second[-1]["payload"]["output"]["answer"]
    assert second[0]["seq"] == first[-1]["seq"] + 1


async def test_rejected_write_is_skipped_and_the_run_still_answers(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("e2", "engineer", TASK))
    events = await collect(runtime.engine.resume_run("e2", approved=False, feedback="not needed"))
    result = next(e for e in events if e["type"] == "TOOL_RESULT")
    assert result["payload"]["ok"] is False
    assert "rejected by the human reviewer: not needed" in result["payload"]["error"]
    assert events[-1]["type"] == "DONE" and events[-1]["payload"]["status"] == "COMPLETED"
    assert "did not run" in events[-1]["payload"]["output"]["answer"]
    assert await runtime.notes.list() == []


async def test_approval_after_a_restart_writes_exactly_one_note(runtime: Runtime) -> None:
    first = await collect(runtime.engine.start_run("e3", "engineer", TASK))
    assert first[-1]["type"] == "INTERRUPT"

    engine2 = restarted(runtime)
    assert engine2.store.get("e3") is None
    second = await collect(engine2.resume_run("e3", approved=True, last_seq=first[-1]["seq"]))
    assert second[-1]["type"] == "DONE"
    assert engine2.store.require("e3").recovered is True
    assert len(await runtime.notes.list()) == 1

    # The worst case: the process dies after the write but before the checkpoint, so the
    # same tool call is executed again on recovery. The idempotency key makes it a no-op.
    call = next(e for e in second if e["type"] == "TOOL_CALL")["payload"]
    deps = runtime.engine.deps
    from agentmesh_runtime.tools import ToolContext

    replay = await deps.executor.execute(
        "record_note",
        call["args"],
        ToolContext(run_id="e3", settings=deps.settings, knowledge=deps.knowledge, notes=deps.notes),
    )
    assert replay.ok and replay.deduplicated is True
    assert len(await runtime.notes.list()) == 1


async def test_cancel_while_waiting_for_tool_approval_writes_nothing(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("e4", "engineer", TASK))
    record = await runtime.engine.cancel_run("e4", reason="changed my mind")
    assert record.status == "CANCELLED"
    with pytest.raises(ValueError):
        await collect(runtime.engine.resume_run("e4", approved=True))
    assert await runtime.notes.list() == []


async def test_token_budget_stops_the_loop_before_any_tool_runs(runtime: Runtime) -> None:
    events = await collect(runtime.engine.start_run("e5", "engineer", TASK, max_total_tokens=1))
    assert events[-1]["type"] == "BUDGET_EXCEEDED"
    assert "TOOL_CALL" not in types(events)
    assert runtime.engine.store.require("e5").status == "FAILED"


class LoopingStub(StubChatModel):
    """A model that would call the calculator forever if nothing stopped it."""

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        rounds = sum(isinstance(m, ToolMessage) for m in messages)
        if not self.bound_tools:
            # The final round: no tools bound, no tool messages, results arrive as text.
            assert rounds == 0, "tool-call messages must not reach a model without tools"
            transcript = str(messages[-1].content)
            assert "Tool results from this run:" in transcript and "calculator(" in transcript
            system = str(messages[0].content)
            assert "record_note" not in system and "knowledge_search" not in system  # no tool talk
            message = AIMessage(content=f"stopped after {transcript.count('-> ok')} tool results")
        else:
            calls = [
                {"name": "calculator", "args": {"expression": f"{rounds} + {i}"}, "id": f"c{rounds}_{i}"}
                for i in range(10)  # asks for 10 calls per round; the limit is 4
            ]
            message = AIMessage(content="", tool_calls=calls)
        message.usage_metadata = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
        return ChatResult(generations=[ChatGeneration(message=message)])


async def test_step_and_fan_out_limits_end_a_runaway_loop_with_an_answer(runtime: Runtime) -> None:
    engine = runtime.engine
    settings = engine.deps.settings.model_copy(
        update={"agent_max_tool_steps": 3, "agent_max_tool_calls_per_step": 4}
    )
    deps = AgentDeps(settings=settings, model=LoopingStub(), memory=engine.deps.memory)
    looping = RunEngine(deps, engine.checkpointer, engine.bus, RunStore())
    events = await collect(looping.start_run("e6", "engineer", "loop forever"))
    assert events[-1]["type"] == "DONE"
    assert len(tools_called(events)) == 3 * 4  # 3 rounds, 4 executed per round, 6 skipped each
    output = events[-1]["payload"]["output"]
    assert output["tool_steps"] == 3 and output["tool_steps_limit"] == 3
    assert output["answer"] == "stopped after 12 tool results"


async def test_input_over_the_character_limit_is_refused_before_any_event(runtime: Runtime) -> None:
    limit = runtime.settings.run_max_input_chars
    with pytest.raises(ValueError, match="limit"):
        await collect(runtime.engine.start_run("e7", "engineer", "x" * (limit + 1)))
    assert runtime.engine.store.get("e7") is None


def test_trim_tool_rounds_drops_whole_rounds_oldest_first() -> None:
    def round_(n: int) -> list[BaseMessage]:
        call = AIMessage(content="", tool_calls=[{"name": "calculator", "args": {}, "id": f"c{n}"}])
        return [call, ToolMessage(content="word " * 400, tool_call_id=f"c{n}", name="calculator")]

    history = [*round_(1), *round_(2), *round_(3)]
    assert trim_tool_rounds(history, budget_tokens=10_000) == history
    trimmed = trim_tool_rounds(history, budget_tokens=900)
    # whole rounds only: a tool result never survives without the call that produced it
    assert len(trimmed) % 2 == 0 and trimmed[-1] is history[-1]
    assert isinstance(trimmed[0], AIMessage) and len(trimmed) < len(history)
    assert trim_tool_rounds(history, budget_tokens=1) == history[-2:]  # the newest round is always kept
    assert trim_tool_rounds([HumanMessage(content="hi")], budget_tokens=1)


class RefusingFinalStub(LoopingStub):
    """Like LoopingStub, but the provider rejects the final (tool-less) completion, as Groq does."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        if not self.bound_tools:
            raise RuntimeError("Error code: 400 - Tool choice is none, but model called a tool")
        return super()._generate(messages, stop, run_manager, **kwargs)


async def test_a_refused_final_completion_still_ends_the_run_with_the_results(runtime: Runtime) -> None:
    engine = runtime.engine
    settings = engine.deps.settings.model_copy(update={"agent_max_tool_steps": 1})
    deps = AgentDeps(settings=settings, model=RefusingFinalStub(), memory=engine.deps.memory)
    refusing = RunEngine(deps, engine.checkpointer, engine.bus, RunStore())
    events = await collect(refusing.start_run("e8", "engineer", "x"))
    assert events[-1]["type"] == "DONE" and events[-1]["payload"]["status"] == "COMPLETED"
    assert any(e["type"] == "LOG" and "final answer failed" in e["payload"]["error"] for e in events)
    output = events[-1]["payload"]["output"]
    assert output["final_answer_by_model"] is False
    assert output["answer"].startswith("The model could not write a final summary")
    assert "calculator(" in output["answer"]
    assert len(output["tool_calls"]) == 4
