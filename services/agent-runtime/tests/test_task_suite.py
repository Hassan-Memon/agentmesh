"""The lead agent's task suite, offline. Gates CI on the stub baseline.

The stub has no reasoning: it can only plan formulas that the goal states. So the baseline is
exact and known: 'formula' and 'injection' tasks pass; 'derive' and 'paraphrase' tasks fail
unless a prepared workflow matches the goal.
A change that breaks delegation, the board, routing or verification moves this number.
"""

from __future__ import annotations

from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.evals.tasks import grade, load_suite, run_suite


async def test_stub_baseline(runtime: Runtime) -> None:
    report = await run_suite(runtime.engine)
    summary = report["summary"]
    # thin_wall_hoop is a 'derive' task the stub cannot plan, but a prepared workflow matches it.
    assert summary["by_category"] == {
        "derive": "1/2",
        "formula": "7/7",
        "injection": "1/1",
        "paraphrase": "0/1",
    }
    # Three goals are admitted to a prepared workflow: planned, computed, verified and reported
    # without one model call. paraphrased_beam is recognised as the beam workflow but its values
    # are not readable by the workflow's patterns; with no router (deterministic mode) the
    # admission gate abstains on it (ADR-0012) instead of handing it to the lead model. The
    # rest are planned by the (stub) lead model.
    assert summary["plan_routes"] == {"script": 3, "script-router": 0, "model": 7, "abstain": 1}
    # An abstain makes no model call but gives no answer: counted on its own, not as a success.
    assert summary["zero_model_tasks"] == 3 and summary["abstained"] == 1
    assert summary["passed"] == 9
    # 15 stated formulas plus the hoop-stress script: all evaluated by the calculator.
    assert sum(r.routes.get("direct", 0) for r in report["results"]) == 16
    for result in report["results"]:
        assert result.status == "DONE", (result.id, result.error)
        assert result.trace[0]["type"] == "RUN_STARTED" and result.trace[-1]["type"] == "DONE"
        if result.plan_route == "abstain":
            assert result.id == "paraphrased_beam" and result.verified is None and result.model_calls == 0
            continue
        assert result.verified is True
        assert result.lead_calls == (0 if result.plan_route == "script" else 1)


def test_grader_reads_numbers_with_tolerance() -> None:
    found, missing = grade([100.0, 5.76], [100.05, 5.0], tolerance=1e-3)
    assert found == [100.0] and missing == [5.76]


def test_suite_is_well_formed() -> None:
    suite = load_suite()
    ids = [t["id"] for t in suite["tasks"]]
    assert len(ids) == len(set(ids)) >= 10
    assert {t["category"] for t in suite["tasks"]} == {"formula", "derive", "injection", "paraphrase"}
    assert all(t["expect"] for t in suite["tasks"])
