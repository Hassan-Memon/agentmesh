"""Lead + specialist workflow: the V3.0-style acceptance checks, all offline.

* a lead and a specialist complete an engineering task with private contexts and a shared,
  revisioned board;
* the two roles switch models by configuration, including onto the native Anthropic adapter;
* cancellation, a cost budget and a runtime restart all stop the run, and `continue` finishes
  it from the checkpoint without repeating (or re-paying for) finished steps.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from agentmesh_bus import InMemoryBus
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.outputs import ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from agentmesh_runtime.agents.contracts import Plan
from agentmesh_runtime.agents.registry import AgentDeps
from agentmesh_runtime.agents.shared_state import apply_writes, write
from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.config import Settings
from agentmesh_runtime.llm import StubChatModel
from agentmesh_runtime.models import AnthropicChatModel, ModelGateway, ModelRef, ModelRefusal
from agentmesh_runtime.models.gateway import ModelTarget
from agentmesh_runtime.runs.engine import RunEngine
from agentmesh_runtime.runs.store import RunStore

from .conftest import collect

GOAL = """Check a simply supported steel beam in bending: span 6 m, uniform load 12 kN/m, \
section modulus 300000 mm^3, allowable stress 165 MPa. What does the project say about checks, \
and does the beam pass?
moment_knm = 12 * 6**2 / 8 [kN*m]
stress_mpa = moment_knm * 1e6 / 300000 [MPa]
utilization = stress_mpa / 165 [-]"""


class Recorder(StubChatModel):
    """Stub that records every prompt it receives, per instance name."""

    calls: ClassVar[dict[str, list[list[BaseMessage]]]] = {}

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        Recorder.calls.setdefault(self.model_name, []).append(list(messages))
        return self._generate(messages, stop, None, **kwargs)


class BlockOnAnalysis(Recorder):
    """Blocks inside the analysis specialist call until cancelled (a slow provider)."""

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if '"kind": "analysis"' in str(messages[-1].content):
            await asyncio.sleep(30)
        return await super()._agenerate(messages, stop, run_manager, **kwargs)


def system_of(messages: list[BaseMessage]) -> str:
    return " ".join(str(m.content) for m in messages if isinstance(m, SystemMessage))


def lead_engine(
    runtime: Runtime, *, lead: StubChatModel, specialist: StubChatModel, **overrides: Any
) -> RunEngine:
    """An engine whose lead and specialist roles are the given models (configured, not demo)."""
    settings = runtime.settings.model_copy(
        update={
            "demo_mode": False,
            "model_lead": f"stub:{lead.model_name}",
            "model_specialist": f"stub:{specialist.model_name}",
            **overrides,
        }
    )
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    gateway.role("lead").chain[0].chat = lead
    gateway.role("specialist").chain[0].chat = specialist
    deps = AgentDeps(
        settings=settings,
        model=StubChatModel(),
        memory=runtime.memory,
        knowledge=runtime.knowledge,
        models=gateway,
    )
    return RunEngine(deps, InMemorySaver(), InMemoryBus(), RunStore())


def restarted(engine: RunEngine) -> RunEngine:
    return RunEngine(engine.deps, engine.checkpointer, engine.bus, RunStore())


@pytest.fixture(autouse=True)
def _reset_recorder() -> None:
    Recorder.calls = {}


def tool_calls(events: list[dict]) -> list[str]:
    return [e["payload"]["args"]["task_id"] for e in events if e["type"] == "TOOL_CALL"]


# ----------------------------------------------------------------- the workflow


async def test_lead_and_specialist_complete_the_beam_check(runtime: Runtime) -> None:
    events = await collect(runtime.engine.start_run("l1", "lead", GOAL))
    assert events[-1]["type"] == "DONE", events[-1]
    out = events[-1]["payload"]["output"]
    entries = out["shared"]["entries"]

    assert entries["moment_knm"]["value"]["value"] == pytest.approx(54.0)
    assert entries["stress_mpa"]["value"]["value"] == pytest.approx(180.0)
    assert entries["utilization"]["value"]["value"] == pytest.approx(180 / 165)
    # Revisions are global and increase in task order; each entry names its author.
    assert [entries[k]["rev"] for k in ("background", "moment_knm", "stress_mpa", "utilization")] == [
        1,
        2,
        3,
        4,
    ]
    assert entries["stress_mpa"]["author"] == "direct:t3"
    assert out["routes"] == {"direct": 3, "specialist": 2}
    assert out["verification"]["ok"] is True
    assert out["verification"]["pass"] == 3
    assert "[stress_mpa rev 3]" in out["answer"]
    # Every delegation is visible as a TOOL_CALL / TOOL_RESULT pair.
    assert tool_calls(events) == ["t1", "t2", "t3", "t4", "t5"]


async def test_calc_tasks_bypass_the_model(runtime: Runtime) -> None:
    engine = lead_engine(
        runtime, lead=Recorder(model_name="lead-a"), specialist=Recorder(model_name="spec-b")
    )
    events = await collect(engine.start_run("l2", "lead", GOAL))
    assert events[-1]["type"] == "DONE"
    # lead: plan + report. specialist: research + analysis. The three formulas: no model at all.
    assert len(Recorder.calls["lead-a"]) == 2
    assert len(Recorder.calls["spec-b"]) == 2
    delegations = events[-1]["payload"]["output"]["delegations"]
    assert [d["model"] for d in delegations if d["route"] == "direct"] == ["calculator"] * 3


async def test_contexts_are_private(runtime: Runtime) -> None:
    engine = lead_engine(
        runtime, lead=Recorder(model_name="lead-a"), specialist=Recorder(model_name="spec-b")
    )
    await collect(engine.start_run("l3", "lead", GOAL))

    research, analysis = Recorder.calls["spec-b"]
    for messages in (research, analysis):
        text = " ".join(str(m.content) for m in messages)
        assert "lead planner" not in text  # never the lead's prompt
        assert "compute moment_knm" not in text  # never another task's instruction
        assert len(messages) == 2  # a fresh conversation: system + its own packet
    analysis_packet = json.loads(str(analysis[-1].content))
    # The analysis task sees exactly the keys it declared, with revisions, nothing else.
    assert set(analysis_packet["board"]) == {"stress_mpa", "utilization"}
    assert analysis_packet["board"]["utilization"]["rev"] == 4

    plan_call, report_call = Recorder.calls["lead-a"]
    report_text = " ".join(str(m.content) for m in report_call)
    assert "engineering specialist" not in report_text  # never a specialist's prompt
    research_passages = json.loads(str(research[-1].content)).get("passages") or []
    for passage in research_passages:
        assert passage["content"][:80] not in report_text  # raw retrieved text stays with the specialist


# ----------------------------------------------------------------- models by configuration


async def test_switching_models_is_configuration(runtime: Runtime) -> None:
    for lead_name, spec_name in (("model-one", "model-two"), ("model-two", "model-one")):
        engine = lead_engine(
            runtime, lead=Recorder(model_name=lead_name), specialist=Recorder(model_name=spec_name)
        )
        events = await collect(engine.start_run(f"sw-{lead_name}", "lead", GOAL))
        cost = events[-1]["payload"]["output"]["cost"]["by_model"]
        assert {(r["role"], r["model"]) for r in cost} == {
            ("lead", f"stub:{lead_name}"),
            ("specialist", f"stub:{spec_name}"),
        }
        served = {m for e in events if e["type"] == "TOKEN_USAGE" for m in e["payload"].get("models", [])}
        assert served == {lead_name, spec_name}


def test_role_config_builds_the_anthropic_adapter_with_price_and_pin() -> None:
    settings = Settings(
        demo_mode=False,
        model_lead="anthropic:claude-opus-5-5,groq:openai/gpt-oss-120b",
        model_specialist="anthropic:claude-haiku-5-5",
        groq_api_key="test",
        _env_file=None,
    )
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    lead = gateway.role("lead")
    assert [str(t.ref) for t in lead.chain] == ["anthropic:claude-opus-5-5", "groq:openai/gpt-oss-120b"]
    assert isinstance(lead.chain[0].chat, AnthropicChatModel)
    assert lead.chain[0].chat.model == "claude-opus-5-5"  # exact id, no alias
    assert lead.chain[1].price is None  # unpriced until configured, never "free"
    spec = gateway.role("specialist").chain[0]
    assert spec.price is not None and spec.price.cost(50_000, 50_000) == pytest.approx(0.03)
    # Haiku's long-context tier
    assert spec.price.cost(200_000, 0) == pytest.approx(0.10)


def test_model_ref_parsing() -> None:
    assert ModelRef.parse("ollama:llama3.2:3b") == ModelRef("ollama", "llama3.2:3b")
    with pytest.raises(ValueError):
        ModelRef.parse("nope:model")
    with pytest.raises(ValueError):
        ModelRef.parse("anthropic")


def test_demo_mode_forces_the_stub_for_every_role() -> None:
    settings = Settings(demo_mode=True, model_lead="anthropic:claude-opus-5-5", _env_file=None)
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    assert str(gateway.role("lead").primary) == "stub:agentmesh-stub"


class FakeMessages:
    """Stands in for `client.messages` / `client.beta.messages` of the anthropic SDK."""

    def __init__(self, log: list[dict], *, refuse: bool = False) -> None:
        self.log = log
        self.refuse = refuse

    async def create(self, **kwargs: Any) -> Any:
        self.log.append(kwargs)
        if self.refuse:
            return SimpleNamespace(
                stop_reason="refusal",
                stop_details=SimpleNamespace(category="cyber"),
                content=[],
                usage=SimpleNamespace(input_tokens=10, output_tokens=0),
                model=kwargs["model"],
            )
        # Answer as the stub would, through the real adapter's response mapping.
        text = StubChatModel()._answer_for(
            kwargs.get("system", "").lower(), kwargs["messages"][-1]["content"]
        )
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(
                input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0
            ),
            model=kwargs["model"],
        )


def fake_anthropic(model: str, log: list[dict], *, refuse: bool = False) -> AnthropicChatModel:
    chat = AnthropicChatModel(model=model, api_key="test")
    messages = FakeMessages(log, refuse=refuse)
    chat._async_client = SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))
    return chat


async def test_specialist_on_the_anthropic_adapter_end_to_end(runtime: Runtime) -> None:
    """The whole workflow with the specialist on the native Messages API adapter (fake transport)."""
    log: list[dict] = []
    engine = lead_engine(runtime, lead=Recorder(model_name="lead-a"), specialist=Recorder(model_name="x"))
    handle = engine.deps.models.role("specialist")
    ref = ModelRef("anthropic", "claude-haiku-5-5")
    handle.chain = [
        ModelTarget(
            ref, fake_anthropic(ref.model, log), engine.deps.models.prices.lookup("anthropic", ref.model)
        )
    ]

    events = await collect(engine.start_run("anth1", "lead", GOAL, max_cost_usd=1.0))
    assert events[-1]["type"] == "DONE", events[-1]
    assert len(log) == 2  # research + analysis went over the Messages API
    assert "system" in log[0] and log[0]["messages"][0]["role"] == "user"
    assert "betas" not in log[0]  # haiku has no server-side fallback
    cost = events[-1]["payload"]["output"]["cost"]
    spec_row = next(r for r in cost["by_model"] if r["role"] == "specialist")
    # 2 calls x (1000 in at $0.10/M + 200 out at $0.50/M)
    assert spec_row["cost_usd"] == pytest.approx(2 * (1000 * 0.10 + 200 * 0.50) / 1e6)
    assert events[-1]["payload"]["cost_usd"] == pytest.approx(spec_row["cost_usd"])


def test_anthropic_request_mapping() -> None:
    from langchain_core.messages import AIMessage, HumanMessage

    chat = AnthropicChatModel(model="claude-opus-5-5", api_key="k", effort="low")
    beta, kwargs = chat.request_kwargs(
        [
            SystemMessage(content="a"),
            SystemMessage(content="b"),
            HumanMessage(content="q1"),
            HumanMessage(content="q2"),
            AIMessage(content="r"),
        ]
    )
    assert beta is True and kwargs["fallbacks"] == "default"
    assert kwargs["system"] == "a\n\nb"
    assert kwargs["messages"] == [
        {"role": "user", "content": "q1\n\nq2"},
        {"role": "assistant", "content": "r"},
    ]
    assert kwargs["output_config"] == {"effort": "low"}
    with pytest.raises(NotImplementedError):
        chat.bind_tools([])


async def test_refusal_falls_back_to_the_next_model() -> None:
    log: list[dict] = []
    settings = Settings(demo_mode=False, model_lead="anthropic:claude-haiku-5-5,stub:backup", _env_file=None)
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    lead = gateway.role("lead")
    lead.chain[0].chat = fake_anthropic("claude-haiku-5-5", log, refuse=True)
    reply, spend = await lead.invoke([SystemMessage(content="x")], node="t")
    assert [s["ok"] for s in spend] == [False, True]
    assert "ModelRefusal" in spend[0]["error"]
    assert spend[1]["served_by"] == "backup"
    with pytest.raises(ModelRefusal):
        fake = fake_anthropic("claude-haiku-5-5", [], refuse=True)
        fake.to_result(SimpleNamespace(stop_reason="refusal", stop_details=None))


# ----------------------------------------------------------------- budgets, cancel, resume


async def test_cost_budget_stops_then_continue_finishes_without_repaying(runtime: Runtime) -> None:
    pricing = json.dumps({"stub:pricey-lead": [100.0, 100.0], "stub:pricey-spec": [100.0, 100.0]})
    engine = lead_engine(
        runtime,
        lead=Recorder(model_name="pricey-lead"),
        specialist=Recorder(model_name="pricey-spec"),
        model_pricing_json=pricing,
    )
    # Re-read prices from the overridden settings for the injected models.
    for role in ("lead", "specialist"):
        target = engine.deps.models.role(role).chain[0]
        target.price = engine.deps.models.prices.lookup("stub", target.ref.model)

    first = await collect(engine.start_run("cb1", "lead", GOAL, max_cost_usd=0.01))
    assert first[-1]["type"] == "BUDGET_EXCEEDED"
    payload = first[-1]["payload"]
    assert "cost budget exceeded" in payload["error"] and payload["resumable"] is True
    assert payload["cost_usd"] > 0.01
    assert len(Recorder.calls["pricey-lead"]) == 1  # the plan; stopped before the next node

    second = await collect(
        engine.resume_run("cb1", approved=False, resume_payload={"mode": "continue", "max_cost_usd": 10.0})
    )
    assert second[0]["type"] == "RESUMED" and second[0]["payload"]["from"] == ["delegate"]
    assert second[-1]["type"] == "DONE"
    # The plan step was checkpointed before the stop, so it was not run (or paid for) again.
    assert len(Recorder.calls["pricey-lead"]) == 2  # plan once + the report
    assert tool_calls(second) == ["t1", "t2", "t3", "t4", "t5"]


async def test_cancel_then_continue_does_not_repeat_finished_tasks(runtime: Runtime) -> None:
    engine = lead_engine(
        runtime, lead=Recorder(model_name="lead-a"), specialist=BlockOnAnalysis(model_name="spec-b")
    )
    events: list[dict] = []

    async def drive() -> None:
        async for e in engine.start_run("cc1", "lead", GOAL):
            events.append(e)

    task = asyncio.create_task(drive())
    for _ in range(300):
        await asyncio.sleep(0.01)
        if any(e["type"] == "TOOL_CALL" and e["payload"]["args"]["task_id"] == "t5" for e in events):
            break
    await engine.cancel_run("cc1", reason="operator stop")
    await asyncio.wait_for(task, timeout=5)
    assert events[-1]["type"] == "CANCELLED"
    assert tool_calls(events) == ["t1", "t2", "t3", "t4", "t5"]

    # Continue with a specialist that answers, from a *restarted* engine (empty run store).
    engine2 = restarted(engine)
    engine2.deps.models.role("specialist").chain[0].chat = Recorder(model_name="spec-b")
    record = await engine2.lookup("cc1", last_seq=events[-1]["seq"])
    assert record is not None and record.status == "FAILED" and "continue" in record.error

    resumed = await collect(engine2.resume_run("cc1", approved=False, resume_payload={"mode": "continue"}))
    assert resumed[-1]["type"] == "DONE"
    assert tool_calls(resumed) == ["t5"]  # only the task that was in flight runs again
    assert resumed[0]["seq"] == events[-1]["seq"] + 1
    entries = resumed[-1]["payload"]["output"]["shared"]["entries"]
    assert entries["assessment"]["rev"] == 5 and not resumed[-1]["payload"]["output"]["shared"]["conflicts"]


async def test_continue_is_refused_for_finished_or_waiting_runs(runtime: Runtime) -> None:
    await collect(runtime.engine.start_run("cr1", "lead", GOAL))
    with pytest.raises(ValueError, match="only a stopped run"):
        await collect(runtime.engine.resume_run("cr1", approved=False, resume_payload={"mode": "continue"}))
    await collect(runtime.engine.start_run("cr2", "reviewer", "Review me"))
    with pytest.raises(ValueError, match="waiting for approval"):
        await collect(runtime.engine.resume_run("cr2", approved=False, resume_payload={"mode": "continue"}))


async def test_a_plan_that_never_validates_fails_the_run(runtime: Runtime) -> None:
    class Garbage(Recorder):
        def _answer_for(self, system: str, user: str) -> str:  # type: ignore[override]
            return "Sure! Here is my plan: do the thing."

    engine = lead_engine(runtime, lead=Garbage(model_name="bad-lead"), specialist=Recorder(model_name="s"))
    events = await collect(engine.start_run("pv1", "lead", GOAL))
    assert events[-1]["type"] == "FAILED"
    assert "no valid plan after one repair attempt" in events[-1]["payload"]["error"]
    assert len(Recorder.calls["bad-lead"]) == 2  # the call and exactly one repair


# ----------------------------------------------------------------- contracts and the board


def test_plan_contract_rejects_bad_dependencies() -> None:
    base = {"id": "t1", "kind": "calc", "instruction": "add", "expression": "1+1", "output_key": "a"}
    Plan.model_validate({"goal": "goal", "tasks": [base]})
    with pytest.raises(ValueError, match="reads"):
        Plan.model_validate({"goal": "goal", "tasks": [{**base, "expression": "{later} * 2"}]})
    with pytest.raises(ValueError, match="needs an expression"):
        Plan.model_validate({"goal": "goal", "tasks": [{**base, "expression": None}]})
    with pytest.raises(ValueError, match="different output_key"):
        Plan.model_validate({"goal": "goal", "tasks": [base, {**base, "id": "t2"}]})


def test_bare_reference_to_an_earlier_key_is_normalised() -> None:
    """Regression from the task suite: gemini-3.5-flash-lite wrote `pcr_n / 1000`."""
    plan = Plan.model_validate(
        {
            "goal": "buckling",
            "tasks": [
                {
                    "id": "t1",
                    "kind": "calc",
                    "instruction": "load",
                    "expression": "pi**2 * 2",
                    "output_key": "pcr_n",
                },
                {
                    "id": "t2",
                    "kind": "calc",
                    "instruction": "in kN",
                    "expression": "pcr_n / 1000",
                    "output_key": "pcr_kn",
                },
                {
                    "id": "t3",
                    "kind": "calc",
                    "instruction": "keep",
                    "expression": "{pcr_kn} + e",
                    "output_key": "x",
                },
            ],
        }
    )
    assert plan.tasks[1].expression == "{pcr_n} / 1000" and plan.tasks[1].reads == ["pcr_n"]
    assert plan.tasks[2].expression == "{pcr_kn} + e"  # braces kept, constant untouched
    assert plan.tasks[0].expression == "pi**2 * 2"


def test_board_is_compare_and_set() -> None:
    board = apply_writes(None, [write("a", 1, author="x", expected_rev=0)])
    assert board["entries"]["a"]["rev"] == 1
    board = apply_writes(board, [write("a", 2, author="y", expected_rev=1)])
    assert board["entries"]["a"] == {"value": 2, "rev": 2, "author": "y", "prev_rev": 1}
    # A writer that read rev 1 is now stale: refused and recorded, value unchanged.
    board = apply_writes(board, [write("a", 3, author="z", expected_rev=1)])
    assert board["entries"]["a"]["value"] == 2
    assert board["conflicts"] == [{"key": "a", "author": "z", "expected_rev": 1, "actual_rev": 2}]
    # Creating a key that already exists with expected_rev=0 is also a conflict.
    board = apply_writes(board, [write("a", 4, author="w", expected_rev=0)])
    assert len(board["conflicts"]) == 2
    assert [entry["rev"] for entry in board["log"]] == [1, 2]
