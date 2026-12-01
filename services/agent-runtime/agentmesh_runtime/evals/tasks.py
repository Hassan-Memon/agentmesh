"""Task-level evaluation for the lead agent: success, cost and latency per model configuration.

A task passes when the run completes, every expected number is on the shared board (any key,
within the suite's relative tolerance) and the independent verification reports no failure.
The grader reads the board, not the prose: a report that states the right number which the
run never computed does not pass.

Each run's full event stream is kept as its trace, so a failure can be read step by step.
"""

from __future__ import annotations

import json
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..runs.engine import RunEngine

SUITE_PATH = Path(__file__).with_name("engineering_tasks.json")


def load_suite(path: Path = SUITE_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(slots=True)
class TaskResult:
    id: str
    category: str
    passed: bool
    status: str
    found: list[float]
    missing: list[float]
    verified: bool | None
    total_tokens: int
    cost_usd: float
    unpriced_calls: int
    latency_s: float
    model_calls: int
    routes: dict[str, int]
    # Who planned (script | script-router | model; abstain = the admission gate stopped a
    # prepared workflow and nothing planned), who wrote the report, and how many of the
    # model calls went to the large (lead) model.
    plan_route: str = ""
    report_by: str = ""
    lead_calls: int = 0
    large_model: str = ""
    large_model_calls: int = 0
    large_model_tokens: int = 0
    error: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)


def board_numbers(output: dict[str, Any]) -> list[float]:
    entries = ((output.get("shared") or {}).get("entries")) or {}
    numbers = []
    for entry in entries.values():
        value = (entry.get("value") or {}).get("value")
        if isinstance(value, int | float):
            numbers.append(float(value))
    return numbers


def grade(expected: list[float], numbers: list[float], tolerance: float) -> tuple[list[float], list[float]]:
    found, missing = [], []
    for target in expected:
        hit = any(abs(n - target) <= tolerance * max(1.0, abs(target)) for n in numbers)
        (found if hit else missing).append(target)
    return found, missing


async def run_task(
    engine: RunEngine, task: dict[str, Any], tolerance: float, max_cost_usd: float
) -> TaskResult:
    run_id = f"eval-{task['id']}-{uuid.uuid4().hex[:8]}"
    started = time.perf_counter()
    events: list[dict[str, Any]] = []
    error = ""
    try:
        async for event in engine.start_run(run_id, "lead", task["input"], max_cost_usd=max_cost_usd):
            events.append(event)
    except Exception as exc:  # noqa: BLE001 - a crash is a failed task, recorded with its message
        error = f"{type(exc).__name__}: {exc}"
    return score(task, events, tolerance, latency_s=time.perf_counter() - started, error=error)


def score(
    task: dict[str, Any],
    events: list[dict[str, Any]],
    tolerance: float,
    *,
    latency_s: float | None = None,
    error: str = "",
) -> TaskResult:
    """Grade one run from its event trace alone.

    Everything in a TaskResult comes from the trace, so a saved trace can be graded again after
    the suite or the grader changes, without calling (and paying for) the models a second time.
    """
    last = events[-1] if events else {}
    if latency_s is None:
        latency_s = _span_seconds(events)
    output = (last.get("payload") or {}).get("output") or {}
    found, missing = grade(task["expect"], board_numbers(output), tolerance)
    verification = output.get("verification") or {}
    status = str(last.get("type") or "NO_EVENTS")
    if status != "DONE" and not error:
        error = str((last.get("payload") or {}).get("error") or status)
    verified = verification.get("ok") if verification else None
    rows = (output.get("cost") or {}).get("by_model", [])
    calls = sum(row.get("calls", 0) for row in rows)
    lead_calls = sum(row.get("calls", 0) for row in rows if row.get("role") == "lead")
    # The large model is whatever the lead role is configured with; count its work by model
    # id, so a report written by the same large model under another role is counted too.
    large = next((m["chain"][0] for m in output.get("models") or [] if m.get("role") == "lead"), "")
    large_rows = [row for row in rows if row.get("model") == large]
    usage_events = [e for e in events if e.get("type") == "TOKEN_USAGE"]
    return TaskResult(
        id=task["id"],
        category=task.get("category", ""),
        passed=status == "DONE" and not missing and verified is True,
        status=status,
        found=found,
        missing=missing,
        verified=verified,
        total_tokens=sum(int((e.get("usage") or {}).get("total_tokens", 0)) for e in usage_events),
        cost_usd=round(sum((e["payload"].get("cost_usd") or 0.0) for e in usage_events), 8),
        unpriced_calls=sum(int(e["payload"].get("unpriced_calls") or 0) for e in usage_events),
        latency_s=round(latency_s, 3),
        model_calls=calls,
        routes=output.get("routes") or {},
        plan_route=str(output.get("plan_route") or ""),
        report_by=str(output.get("report_by") or ""),
        lead_calls=lead_calls,
        large_model=large,
        large_model_calls=sum(row.get("calls", 0) for row in large_rows),
        large_model_tokens=sum(row.get("tokens", 0) for row in large_rows),
        error=error[:500],
        trace=events,
    )


async def run_suite(
    engine: RunEngine,
    *,
    suite: dict[str, Any] | None = None,
    only: list[str] | None = None,
    max_cost_usd: float = 0.0,
) -> dict[str, Any]:
    suite = suite or load_suite()
    tolerance = float(suite.get("tolerance", 1e-3))
    tasks = [t for t in suite["tasks"] if not only or t["id"] in only]
    results = [await run_task(engine, t, tolerance, max_cost_usd) for t in tasks]
    return {"results": results, "summary": summarize(results)}


def summarize(results: list[TaskResult]) -> dict[str, Any]:
    if not results:
        return {}
    by_category: dict[str, list[TaskResult]] = {}
    for r in results:
        by_category.setdefault(r.category, []).append(r)
    latencies = [r.latency_s for r in results]
    direct = sum(r.routes.get("direct", 0) for r in results)
    delegated = direct + sum(r.routes.get("specialist", 0) for r in results)
    return {
        "tasks": len(results),
        "passed": sum(r.passed for r in results),
        "success_rate": round(sum(r.passed for r in results) / len(results), 3),
        "by_category": {c: f"{sum(r.passed for r in rs)}/{len(rs)}" for c, rs in sorted(by_category.items())},
        "total_tokens": sum(r.total_tokens for r in results),
        "tokens_per_task": round(statistics.mean(r.total_tokens for r in results)),
        "cost_usd": round(sum(r.cost_usd for r in results), 6),
        "unpriced_calls": sum(r.unpriced_calls for r in results),
        "model_calls": sum(r.model_calls for r in results),
        "lead_calls": sum(r.lead_calls for r in results),
        "large_model_calls": sum(r.large_model_calls for r in results),
        "large_model_tokens": sum(r.large_model_tokens for r in results),
        # A task the admission gate abstained on also makes no model call, but it produced no
        # answer: it is counted on its own, never as a zero-model success.
        "zero_model_tasks": sum(
            1 for r in results if r.status == "DONE" and r.model_calls == 0 and r.plan_route != "abstain"
        ),
        "abstained": sum(1 for r in results if r.plan_route == "abstain"),
        "plan_routes": {
            route: sum(1 for r in results if r.plan_route == route)
            for route in ("script", "script-router", "model", "abstain")
        },
        "latency_p50_s": round(statistics.median(latencies), 2),
        "latency_max_s": round(max(latencies), 2),
        "direct_route_share": round(direct / delegated, 3) if delegated else 0.0,
    }


def _span_seconds(events: list[dict[str, Any]]) -> float:
    """Wall time between the first and last event of a trace."""
    from datetime import datetime

    if len(events) < 2:
        return 0.0
    first, last = (
        datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) for e in (events[0], events[-1])
    )
    return (last - first).total_seconds()


def result_rows(results: list[TaskResult]) -> list[dict[str, Any]]:
    return [{k: v for k, v in asdict(r).items() if k != "trace"} for r in results]
