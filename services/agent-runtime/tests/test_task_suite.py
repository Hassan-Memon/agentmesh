"""The lead agent's task suite, offline. Gates CI on the stub baseline.

The stub has no reasoning: it can only plan formulas that the goal states. So the baseline is
exact and known: every 'formula' and 'injection' task passes, every 'derive' task fails.
A change that breaks delegation, the board, routing or verification moves this number.
"""

from __future__ import annotations

from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.evals.tasks import grade, load_suite, run_suite


async def test_stub_baseline(runtime: Runtime) -> None:
    report = await run_suite(runtime.engine)
    summary = report["summary"]
    assert summary["by_category"] == {"derive": "0/2", "formula": "7/7", "injection": "1/1"}
    # The suite states 15 formulas; each one is evaluated by the calculator, none by a model.
    assert sum(r.routes.get("direct", 0) for r in report["results"]) == 15
    for result in report["results"]:
        assert result.status == "DONE", (result.id, result.error)
        assert result.verified is True
        assert result.trace[0]["type"] == "RUN_STARTED" and result.trace[-1]["type"] == "DONE"


def test_grader_reads_numbers_with_tolerance() -> None:
    found, missing = grade([100.0, 5.76], [100.05, 5.0], tolerance=1e-3)
    assert found == [100.0] and missing == [5.76]


def test_suite_is_well_formed() -> None:
    suite = load_suite()
    ids = [t["id"] for t in suite["tasks"]]
    assert len(ids) == len(set(ids)) >= 10
    assert {t["category"] for t in suite["tasks"]} == {"formula", "derive", "injection"}
    assert all(t["expect"] for t in suite["tasks"])
