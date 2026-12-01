"""Trace the prepared-workflow admission path for a set of goals, offline.

Usage (from services/agent-runtime):

    uv run python -m scripts.admission_trace --label before

For every case in the cases file (default: the Vector starter's routing_cases.json) it records

* the library view: for each workflow, which `match` patterns hit (with the text they hit),
  every place each parameter pattern matches (not just the first one `extract` keeps), the
  extracted parameters, and the deterministic `WorkflowLibrary.match` result;
* the route actually taken by the lead graph's `route` node, run through the real `RunEngine`
  with `LEAD_ROUTER=deterministic` and stub models: plan route, workflow, parameters, who wrote
  the report, model calls and the first lines of the answer;
* expected vs actual admission (`eligible` = a prepared workflow made the plan).

No provider is configured and outbound sockets are refused for the whole process, so a run
that tried to reach the network would fail rather than pass silently.

Writes docs/evals/admission/<label>.json and <label>.md.
"""

from __future__ import annotations

import os

# Same offline settings as tests/conftest.py; must precede agentmesh_runtime imports.
os.environ["DEMO_MODE"] = "1"
os.environ["BUS_URL"] = "memory://"
os.environ.pop("DATABASE_URL", None)

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from agentmesh_bus import InMemoryBus  # noqa: E402
from langchain_core.outputs import ChatResult  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from agentmesh_runtime.agents.registry import AgentDeps  # noqa: E402
from agentmesh_runtime.agents.workflows import _NUMBER, Workflow, WorkflowLibrary  # noqa: E402
from agentmesh_runtime.bootstrap import build_runtime  # noqa: E402
from agentmesh_runtime.config import Settings  # noqa: E402
from agentmesh_runtime.llm import StubChatModel  # noqa: E402
from agentmesh_runtime.models import ModelGateway  # noqa: E402
from agentmesh_runtime.runs.engine import RunEngine  # noqa: E402
from agentmesh_runtime.runs.store import RunStore  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CASES = REPO / "docs" / "Vector_Hassan_Memon_Starter" / "routing_cases.json"
OUT = REPO / "docs" / "evals" / "admission"
PREPARED_ROUTES = {"script", "script-router"}


# --------------------------------------------------------------------------- offline guard


def _refuse_network() -> None:
    """Refuse every connection that is not to loopback (asyncio on Windows uses a loopback pair)."""
    loopback = {"127.0.0.1", "::1", "localhost"}

    def guard(original):
        def connect(self, address, *args, **kwargs):
            host = address[0] if isinstance(address, tuple) else address
            if host not in loopback:
                raise RuntimeError(f"admission_trace is offline: connection to {address!r} refused")
            return original(self, address, *args, **kwargs)

        return connect

    socket.socket.connect = guard(socket.socket.connect)  # type: ignore[method-assign]
    socket.socket.connect_ex = guard(socket.socket.connect_ex)  # type: ignore[method-assign]


class CountingStub(StubChatModel):
    """The offline stub model, counting calls so the trace shows whether a model was used."""

    calls: int = 0

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        type(self).calls += 1
        return self._generate(messages, stop, None, **kwargs)


# --------------------------------------------------------------------------- library view


def library_view(workflow: Workflow, goal: str) -> dict[str, Any]:
    """What the deterministic matcher sees, including matches `extract` silently drops."""
    match_patterns = []
    for pattern in workflow.match:
        hit = re.search(pattern, goal, flags=re.IGNORECASE)
        match_patterns.append({"pattern": pattern, "hit": hit.group(0) if hit else None})
    parameters = {}
    for parameter in workflow.parameters:
        occurrences = []
        for pattern in parameter.patterns:
            regex = pattern.replace("NUM", f"({_NUMBER})")
            for m in re.finditer(regex, goal, flags=re.IGNORECASE):
                occurrences.append({"pattern": pattern, "text": m.group(0), "value": float(m.group(1))})
        parameters[parameter.name] = {
            "extracted": parameter.extract(goal),
            "occurrences": occurrences,
        }
    extracted = workflow.extract(goal)
    return {
        "recognises": workflow.recognises(goal),
        "match_patterns": match_patterns,
        "parameters": parameters,
        "extract": extracted,
    }


# --------------------------------------------------------------------------- route view


def engine_for(runtime: Any, router: str) -> RunEngine:
    settings: Settings = runtime.settings.model_copy(
        update={
            "demo_mode": False,
            "lead_router": router,
            "model_lead": "stub:lead",
            "model_specialist": "stub:small",
        }
    )
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    stub = CountingStub(model_name="stub")
    for role in ("lead", "specialist", "router", "reporter"):
        gateway.role(role).chain[0].chat = stub
    deps = AgentDeps(
        settings=settings,
        model=StubChatModel(),
        memory=runtime.memory,
        knowledge=runtime.knowledge,
        models=gateway,
    )
    return RunEngine(deps, InMemorySaver(), InMemoryBus(), RunStore())


async def route_view(engine: RunEngine, run_id: str, goal: str) -> dict[str, Any]:
    CountingStub.calls = 0
    events = [e async for e in engine.start_run(run_id, "lead", goal)]
    route_log = next(
        (
            e.get("payload") or {}
            for e in events
            if e["type"] == "LOG" and "plan route" in str((e.get("payload") or {}).get("message", ""))
        ),
        {},
    )
    last = events[-1]
    out = (last.get("payload") or {}).get("output") or {}
    answer = str(out.get("answer") or "")
    return {
        "final_event": last["type"],
        "route_log": route_log.get("message"),
        "plan_route": out.get("plan_route", route_log.get("route")),
        "workflow": out.get("workflow"),
        "nodes": [e["node"] for e in events if e["type"] == "NODE_STARTED"],
        "report_by": out.get("report_by"),
        "model_calls_reported": out.get("model_calls"),
        "stub_model_calls": CountingStub.calls,
        "answer_head": answer.splitlines()[:4],
    }


# --------------------------------------------------------------------------- main


def git_head() -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "services/agent-runtime/agentmesh_runtime"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return sha + (" (runtime modified)" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


async def run(cases: list[dict[str, Any]], router: str) -> list[dict[str, Any]]:
    runtime = await build_runtime(
        Settings(demo_mode=True, bus_url="memory://", database_url=None, _env_file=None), offline=True
    )
    try:
        engine = engine_for(runtime, router)
        # The same library object the route node uses (AgentDeps loads it in __post_init__).
        library: WorkflowLibrary = engine.deps.workflows
        rows = []
        for case in cases:
            goal = case["goal"]
            hit = library.match(goal)
            route = await route_view(engine, f"admission-{case['id']}", goal)
            actual = "eligible" if route["plan_route"] in PREPARED_ROUTES else "abstain"
            rows.append(
                {
                    "id": case["id"],
                    "goal": goal,
                    "expected_admission": case.get("expected_admission"),
                    "actual_admission": actual,
                    "correct": actual == case.get("expected_admission"),
                    "matched": hit is not None,
                    "matched_workflow": hit[0].name if hit else None,
                    "extracted_params": hit[1] if hit else None,
                    "route": route,
                    "library": {w: library_view(library.get(w), goal) for w in library.names()},
                }
            )
        return rows
    finally:
        await runtime.close()


def markdown(label: str, meta: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Admission trace: {label}",
        "",
        f"- commit: `{meta['commit']}`",
        f"- router mode: `{meta['router']}`; offline (stub models, sockets refused)",
        f"- cases: `{meta['cases']}`",
        f"- correct: {meta['correct']}/{meta['total']}",
        "",
        "| case | expected | actual | ok | route | workflow | extracted parameters | report by "
        "| model calls |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        params = ", ".join(f"{k}={v:g}" for k, v in (r["extracted_params"] or {}).items()) or "-"
        wf = (r["route"]["workflow"] or {}).get("name") or "-"
        lines.append(
            f"| {r['id']} | {r['expected_admission']} | {r['actual_admission']} | "
            f"{'yes' if r['correct'] else '**NO**'} | {r['route']['plan_route']} | {wf} | {params} | "
            f"{r['route']['report_by'] or '-'} | {r['route']['stub_model_calls']} |"
        )
    lines += ["", "## Per case", ""]
    for r in rows:
        lines.append(f"### {r['id']}  ({r['expected_admission']} expected, {r['actual_admission']} actual)")
        lines.append("")
        lines.append(f"> {r['goal']}")
        lines.append("")
        lines.append(f"- route log: `{r['route']['route_log']}`")
        for name, view in r["library"].items():
            if not view["recognises"] and not any(p["occurrences"] for p in view["parameters"].values()):
                continue
            hits = ", ".join(f"`{m['pattern']}`→{m['hit']!r}" for m in view["match_patterns"])
            lines.append(f"- `{name}` recognises={view['recognises']} ({hits})")
            for pname, p in view["parameters"].items():
                occ = "; ".join(f"{o['text']!r}" for o in p["occurrences"]) or "none"
                flag = "  ⚠ several matches, first kept" if len(p["occurrences"]) > 1 else ""
                lines.append(f"  - {pname}: extracted={p['extracted']} from [{occ}]{flag}")
        if r["route"]["answer_head"]:
            lines.append("- answer: " + " / ".join(r["route"]["answer_head"]))
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--label", default="before")
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--router", choices=["deterministic", "off"], default="deterministic")
    args = parser.parse_args()
    _refuse_network()
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    rows = asyncio.run(run(cases, args.router))
    meta = {
        "label": args.label,
        "commit": git_head(),
        "router": args.router,
        "cases": os.path.relpath(args.cases, REPO).replace("\\", "/"),
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "correct": sum(r["correct"] for r in rows),
        "total": len(rows),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{args.label}.json").write_text(
        json.dumps({"meta": meta, "cases": rows}, indent=2), encoding="utf-8"
    )
    (OUT / f"{args.label}.md").write_text(markdown(args.label, meta, rows), encoding="utf-8")
    for r in rows:
        print(
            f"{r['id']:<18} expected={r['expected_admission']:<9} actual={r['actual_admission']:<9} "
            f"{'ok' if r['correct'] else 'WRONG'}  route={r['route']['plan_route']}"
        )
    print(f"{meta['correct']}/{meta['total']} correct -> {OUT / (args.label + '.json')}")
    return 0 if meta["correct"] == meta["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
