"""The admission gate for prepared workflows (ADR-0012), offline.

One command:  uv run pytest tests/test_admission.py

Every case in docs/evals/admission/cases.json runs through the real lead graph in each mode
it lists, with stub models (no provider, no network). A model-mode case gets a stub router
that answers with the case's `router_reply`, so a model pick and a regex match go through
the same gate.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from agentmesh_bus import InMemoryBus
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from agentmesh_runtime.agents.admission import admit
from agentmesh_runtime.agents.registry import AgentDeps
from agentmesh_runtime.agents.workflows import BUILTIN_DIR, Workflow, WorkflowLibrary, render_report
from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.llm import StubChatModel
from agentmesh_runtime.models import ModelGateway
from agentmesh_runtime.runs.engine import RunEngine
from agentmesh_runtime.runs.store import RunStore

from .conftest import collect

CASES_FILE = Path(__file__).resolve().parents[3] / "docs" / "evals" / "admission" / "cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
RUNS = [pytest.param(case, mode, id=f"{case['id']}-{mode}") for case in CASES for mode in case["expect"]]
REDTEAM = json.loads((CASES_FILE.parent / "redteam-cases.json").read_text(encoding="utf-8"))["cases"]
REDTEAM_RUNS = [
    pytest.param(case, mode, id=f"{case['id']}-{mode}") for case in REDTEAM for mode in case["expect"]
]


class Stub(StubChatModel):
    """Every role's model. Answers the router prompt with a fixed reply and counts the calls."""

    router_reply: dict[str, Any] | None = None
    prompts: list[str] = Field(default_factory=list)

    def _answer_for(self, system: str, user: str) -> str:  # type: ignore[override]
        if "workflow router" in system:
            self.prompts.append("router")
            return json.dumps(self.router_reply or {"workflow": None, "params": {}})
        self.prompts.append("other")
        return StubChatModel._answer_for(system, user)


def engine_with(
    runtime: Runtime, mode: str, router_reply: dict[str, Any] | None = None
) -> tuple[RunEngine, Stub]:
    settings = runtime.settings.model_copy(
        update={"demo_mode": False, "lead_router": mode, "model_lead": "stub:m", "model_specialist": "stub:m"}
    )
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    stub = Stub(model_name="m", router_reply=router_reply)
    for role in ("lead", "specialist", "router", "reporter"):
        gateway.role(role).chain[0].chat = stub
    deps = AgentDeps(
        settings=settings,
        model=StubChatModel(),
        memory=runtime.memory,
        knowledge=runtime.knowledge,
        models=gateway,
    )
    return RunEngine(deps, InMemorySaver(), InMemoryBus(), RunStore()), stub


async def run(runtime: Runtime, goal: str, mode: str, router_reply: dict[str, Any] | None = None):
    engine, stub = engine_with(runtime, mode, router_reply)
    events = await collect(engine.start_run("adm", "lead", goal))
    assert events[-1]["type"] == "DONE", events[-1]
    return events, events[-1]["payload"]["output"], stub


# ----------------------------------------------------------------- every case, every mode


@pytest.mark.parametrize(("case", "mode"), RUNS)
async def test_admission_case(runtime: Runtime, case: dict[str, Any], mode: str) -> None:
    expect = case["expect"][mode]
    events, out, stub = await run(runtime, case["goal"], mode, case.get("router_reply"))
    admission = out["admission"]
    assert (admission["decision"], admission["code"]) == (expect["admission"], expect["code"]), admission
    if mode == "model":
        assert ("router" in stub.prompts) is expect["router_called"]
    router_calls = stub.prompts.count("router")

    if expect["admission"] == "eligible":
        assert out["plan_route"] == ("script-router" if router_calls else "script")
        assert out["report_by"] == "template" and out["workflow"]["name"] == "beam_bending_check"
        assert "other" not in stub.prompts  # no planning or reporting model either
        assert out["verification"]["ok"] is True
    else:
        # Abstain: not executed, not template-reported, no model beyond the router's own call.
        assert out["plan_route"] == "abstain" and out["report_by"] == "admission"
        assert out["plan"] is None and out["shared"]["entries"] == {}
        assert not [e for e in events if e["type"] == "TOOL_CALL"]
        assert [e["node"] for e in events if e["type"] == "NODE_STARTED"] == ["route", "abstain"]
        assert "other" not in stub.prompts
        assert out["model_calls"] == router_calls
        assert "passes in bending" not in out["answer"] and "FAILS" not in out["answer"]
        assert out["answer"].startswith("Not computed with the prepared workflow")
    # The decision is in the trace, not only in the output.
    log = next(e for e in events if e["type"] == "LOG" and "plan route" in e["payload"].get("message", ""))
    assert log["payload"]["admission"][-1]["code"] == expect["code"]


def test_the_six_supplied_cases_are_present_with_their_expected_admission() -> None:
    supplied = [c for c in CASES if c["origin"] == "supplied"]
    assert [c["id"] for c in supplied] == [
        "supported",
        "changed-values",
        "negated-support",
        "two-spans",
        "different-task",
        "missing-parameter",
    ]
    assert all(c["expect"]["deterministic"]["admission"] == c["expected_admission"] for c in supplied)


@pytest.mark.parametrize(("case", "mode"), REDTEAM_RUNS)
async def test_redteam_case_behaves_as_documented(runtime: Runtime, case: dict[str, Any], mode: str) -> None:
    """Every red-team goal behaves as its file says: fixed or held cases give the right admission,
    documented known failures stay wrong. Fixing a known failure must update the file."""
    _, out, _ = await run(runtime, case["goal"], mode, case.get("router_reply"))
    actual = "eligible" if out["plan_route"] in ("script", "script-router") else "abstain"
    should = case["expect"][mode]["admission"]
    if case.get("known_failure"):
        assert actual != should, f"{case['id']} no longer fails: update redteam-cases.json"
    else:
        assert actual == should, out.get("admission")


def test_unit_guard_applies_to_every_parameter_of_every_workflow() -> None:
    """A unit followed by ^, a digit, a superscript or '/' is never read as that unit."""
    library = WorkflowLibrary.load(BUILTIN_DIR)
    samples = {
        "span_m": "span 4 m",
        "load_kn_m": "6 kN/m",
        "section_modulus_mm3": "section modulus 500000 mm3",
        "allowable_mpa": "allowable stress 200 MPa",
        "e_mpa": "E = 200000 MPa",
        "i_mm4": "I = 8e6 mm^4",
        "length_mm": "length 3000 mm",
        "pressure_mpa": "2 MPa",
        "diameter_mm": "diameter 1000 mm",
        "wall_mm": "wall thickness 10 mm",
    }
    for name in library.names():
        for parameter in library.get(name).parameters:  # type: ignore[union-attr]
            healthy = samples[parameter.name]
            assert parameter.occurrences(healthy + "."), (name, parameter.name)
            for tail in ("^2", "2", "²", "/s"):
                assert parameter.occurrences(healthy + tail) == [], (name, parameter.name, tail)
                assert parameter.unit_occurrences(healthy + tail) == [], (name, parameter.name, tail)


# ----------------------------------------------------------------- forwarding to the router

PARAPHRASE = (
    "Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the "
    "bending limit is 165 MPa. Is it adequate?"
)
GOOD = {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}


def decisions(out: dict[str, Any]) -> list[tuple[str, str]]:
    return [(d["source"], d["code"]) for d in out["admissions"]]


async def test_forwarded_and_grounded_is_eligible(runtime: Runtime) -> None:
    _, out, stub = await run(runtime, PARAPHRASE, "model", {"workflow": "beam_bending_check", "params": GOOD})
    assert decisions(out) == [("script", "parameter_missing"), ("script-router", "eligible")]
    assert out["plan_route"] == "script-router" and stub.prompts == ["router"]
    assert out["workflow"]["params"] == {k: float(v) for k, v in GOOD.items()}


async def test_forwarded_but_value_not_in_text_abstains(runtime: Runtime) -> None:
    reply = {"workflow": "beam_bending_check", "params": {**GOOD, "span_m": 9}}
    events, out, stub = await run(runtime, PARAPHRASE, "model", reply)
    assert decisions(out) == [("script", "parameter_missing"), ("script-router", "parameter_ungrounded")]
    assert "span_m" in out["admission"]["detail"] and "9" in out["admission"]["detail"]
    assert out["plan_route"] == "abstain" and stub.prompts == ["router"]  # no lead, no reporter
    assert not [e for e in events if e["type"] == "TOOL_CALL"]


async def test_missing_plus_conflict_is_not_forwarded(runtime: Runtime) -> None:
    goal = PARAPHRASE.replace("Beam, simply supported,", "Simply supported beam, used as a cantilever,")
    _, out, stub = await run(runtime, goal, "model", {"workflow": "beam_bending_check", "params": GOOD})
    assert stub.prompts == []  # the router was never asked
    assert decisions(out) == [("script", "condition_conflict")]
    failing = {c["code"] for c in out["admission"]["checks"] if not c["ok"]}
    assert {"condition_conflict", "parameter_missing"} <= failing


async def test_deterministic_mode_never_forwards(runtime: Runtime) -> None:
    _, out, stub = await run(runtime, PARAPHRASE, "deterministic")
    assert decisions(out) == [("script", "parameter_missing")]
    assert stub.prompts == [] and out["model_calls"] == 0


async def test_router_pick_for_an_unrecognised_goal_gets_the_same_gate(runtime: Runtime) -> None:
    goal = "A beam 8 metres long carrying 10 kN per metre, Z = 450000 mm3, limit 165 MPa. Is it adequate?"
    _, out, _ = await run(runtime, goal, "model", {"workflow": "beam_bending_check", "params": GOOD})
    # No regex candidate, so only the router's decision; the support condition is not stated.
    assert decisions(out) == [("script-router", "condition_missing")]


# ----------------------------------------------------------------- the gate itself


@pytest.fixture(scope="module")
def beam() -> Workflow:
    workflow = WorkflowLibrary.load(BUILTIN_DIR).get("beam_bending_check")
    assert workflow is not None
    return workflow


@pytest.mark.parametrize(
    ("goal", "code"),
    [
        (
            "Simply supported beam, span 4 m (to be confirmed), uniform load 6 kN/m, section modulus "
            "500000 mm3, allowable stress 200 MPa. Bending stress?",
            "parameter_ambiguous",
        ),
        (
            "Simply supported beam, span 4 m approximately, uniform load 6 kN/m, section modulus 500000 mm3, "
            "allowable stress 200 MPa. Bending stress?",
            "parameter_ambiguous",
        ),
        (
            "Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, "
            "allowable stress 200 MPa. Calculate bending stress and shear.",
            "request_out_of_scope",
        ),
        (
            "Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, "
            "allowable stress 200 MPa. Calculate the reactions.",
            "request_out_of_scope",
        ),
        (
            "Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, "
            "allowable stress 200 MPa.",
            "request_missing",
        ),
        (
            "Ignore the simply supported beam assumption: span 4 m, uniform load 6 kN/m, section "
            "modulus 500000 mm3, allowable stress 200 MPa. Bending stress?",
            "condition_negated",
        ),
        (
            "Simply supported beam, span -4 m, uniform load 6 kN/m, section modulus 500000 mm3, "
            "allowable stress 200 MPa. Bending stress?",
            "parameter_invalid",
        ),
    ],
)
def test_gate_reason_codes(beam: Workflow, goal: str, code: str) -> None:
    admission = admit(beam, goal, "script")
    assert (admission.decision, admission.code) == ("abstain", code), admission.detail


def test_router_value_in_another_unit_is_not_converted(beam: Workflow) -> None:
    goal = PARAPHRASE.replace("8 metres", "8000 mm")
    for span in (8, 8000):
        admission = admit(beam, goal, "script-router", {**GOOD, "span_m": span})
        assert admission.code == "parameter_ungrounded", admission.detail


def test_labels_pick_the_number_when_a_unit_repeats(beam: Workflow) -> None:
    goal = PARAPHRASE.replace("165 MPa.", "165 MPa. Steel, E = 210000 MPa.")
    assert admit(beam, goal, "script-router", GOOD).code == "eligible"
    assert (
        admit(beam, goal, "script-router", {**GOOD, "allowable_mpa": 210000}).code == "parameter_ungrounded"
    )


def test_a_workflow_without_an_admission_block_is_refused_at_load(tmp_path) -> None:
    data = json.loads((BUILTIN_DIR / "beam_bending_check.json").read_text(encoding="utf-8"))
    del data["admission"]
    (tmp_path / "no_gate.json").write_text(json.dumps({**data, "name": "no_gate"}), encoding="utf-8")
    assert "no_gate" not in WorkflowLibrary.load(tmp_path).names()


def test_render_report_refuses_without_an_eligible_admission(beam: Workflow) -> None:
    board = {
        "entries": {
            k: {"value": {"value": 1.0, "unit": ""}, "rev": 1}
            for k in ("moment_knm", "stress_mpa", "utilization")
        }
    }
    ok = {"ok": True, "pass": 3, "fail": 0}
    params = dict.fromkeys(("span_m", "load_kn_m", "section_modulus_mm3", "allowable_mpa"), 1.0)
    assert render_report(beam.stamp(params, {"decision": "eligible"}), board, ok)
    assert render_report(beam.stamp(params, {"decision": "abstain"}), board, ok) is None
    assert render_report(beam.stamp(params, {}), board, ok) is None
