"""Trace prepared-workflow admission for a set of goals through the real lead graph, offline.

Usage (from services/agent-runtime):

    uv run python -m scripts.admission_trace --label after

Every case in docs/evals/admission/cases.json runs in each mode listed under its `expect`
(`deterministic`, and `model` with a stub router that answers with the case's `router_reply`).
Per case and mode it records the route taken, the workflow and parameters used, who wrote the
report, the model calls (router vs any other role), whether anything was executed, the
admission decisions when the runtime makes them (script route, then router), and expected vs
actual admission. "Eligible" in the trace means a prepared workflow made the plan.

The script only reads what a run emits, so the same script traces the runtime before the gate
existed (a runtime without admission records simply has none) and after.

No provider is configured, every model is a stub, and connections to anything but loopback are
refused for the whole process. Exit status 0 only when every case gives the expected admission.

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
import socket  # noqa: E402
import subprocess  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from agentmesh_bus import InMemoryBus  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from pydantic import Field  # noqa: E402

from agentmesh_runtime.agents.registry import AgentDeps  # noqa: E402
from agentmesh_runtime.bootstrap import build_runtime  # noqa: E402
from agentmesh_runtime.config import Settings  # noqa: E402
from agentmesh_runtime.llm import StubChatModel  # noqa: E402
from agentmesh_runtime.models import ModelGateway  # noqa: E402
from agentmesh_runtime.runs.engine import RunEngine  # noqa: E402
from agentmesh_runtime.runs.store import RunStore  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CASES = REPO / "docs" / "evals" / "admission" / "cases.json"
OUT = REPO / "docs" / "evals" / "admission"
PREPARED_ROUTES = {"script", "script-router"}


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


class Stub(StubChatModel):
    """Every role's model: the offline stub, answering the router prompt with a fixed reply."""

    router_reply: dict[str, Any] | None = None
    prompts: list[str] = Field(default_factory=list)

    def _answer_for(self, system: str, user: str) -> str:  # type: ignore[override]
        if "workflow router" in system:
            self.prompts.append("router")
            return json.dumps(self.router_reply or {"workflow": None, "params": {}})
        self.prompts.append("other")
        return StubChatModel._answer_for(system, user)


def load_cases(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    for case in cases:  # a bare list (the supplied file) is deterministic-only
        if "expect" not in case:
            case["expect"] = {"deterministic": {"admission": case["expected_admission"]}}
    return cases


async def trace_case(runtime: Any, case: dict[str, Any], mode: str) -> dict[str, Any]:
    settings = runtime.settings.model_copy(
        update={"demo_mode": False, "lead_router": mode, "model_lead": "stub:m", "model_specialist": "stub:m"}
    )
    gateway = ModelGateway(settings, StubChatModel(), "stub")
    stub = Stub(model_name="m", router_reply=case.get("router_reply") if mode == "model" else None)
    for role in ("lead", "specialist", "router", "reporter"):
        gateway.role(role).chain[0].chat = stub
    deps = AgentDeps(
        settings=settings,
        model=StubChatModel(),
        memory=runtime.memory,
        knowledge=runtime.knowledge,
        models=gateway,
    )
    engine = RunEngine(deps, InMemorySaver(), InMemoryBus(), RunStore())
    events = [e async for e in engine.start_run(f"adm-{case['id']}-{mode}", "lead", case["goal"])]
    out = (events[-1].get("payload") or {}).get("output") or {}
    route_log = next(
        (
            (e.get("payload") or {}).get("message")
            for e in events
            if e["type"] == "LOG" and "plan route" in str((e.get("payload") or {}).get("message", ""))
        ),
        None,
    )
    plan_route = out.get("plan_route")
    expect = case["expect"][mode]
    actual = "eligible" if plan_route in PREPARED_ROUTES else "abstain"
    admissions = [
        {k: d.get(k) for k in ("source", "workflow", "decision", "code", "detail")}
        for d in out.get("admissions") or []
    ]
    final_code = admissions[-1]["code"] if admissions else None
    router_calls = stub.prompts.count("router")
    correct = actual == expect["admission"]
    if "code" in expect and admissions:
        correct = correct and final_code == expect["code"]
    if mode == "model" and "router_called" in expect:
        correct = correct and (router_calls > 0) is expect["router_called"]
    workflow = out.get("workflow") or {}
    known = case.get("known_failure")
    return {
        "id": case["id"],
        "origin": case.get("origin", "supplied"),
        "mode": mode,
        "goal": case["goal"],
        "router_reply": case.get("router_reply") if mode == "model" else None,
        "expected_admission": expect["admission"],
        "expected_code": expect.get("code"),
        "actual_admission": actual,
        "actual_code": final_code,
        "correct": correct,
        # A documented known failure is expected to stay wrong; either way round is "as documented".
        "known_failure": known,
        "as_documented": correct is not bool(known),
        "status": case.get("status"),
        "final_event": events[-1]["type"],
        "plan_route": plan_route,
        "route_log": route_log,
        "workflow": workflow.get("name"),
        "params": workflow.get("params"),
        "report_by": out.get("report_by"),
        "router_calls": router_calls,
        "other_model_calls": stub.prompts.count("other"),
        "tool_calls": sum(1 for e in events if e["type"] == "TOOL_CALL"),
        "nodes": [e["node"] for e in events if e["type"] == "NODE_STARTED"],
        "admissions": admissions,
        "answer_head": str(out.get("answer") or "").splitlines()[:4],
    }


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
        return sha + (" + uncommitted runtime changes" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


async def run(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    runtime = await build_runtime(
        Settings(demo_mode=True, bus_url="memory://", database_url=None, _env_file=None), offline=True
    )
    try:
        return [await trace_case(runtime, case, mode) for case in cases for mode in case["expect"]]
    finally:
        await runtime.close()


def markdown(meta: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Admission trace: {meta['label']}",
        "",
        f"- commit: `{meta['commit']}`",
        "- offline: stub models for every role, no provider configured, non-loopback sockets refused",
        f"- cases: `{meta['cases']}`",
        f"- correct: **{meta['correct']}/{meta['total']}** case-mode runs"
        + (f"; documented known failures: {meta['known_failures']}" if meta["known_failures"] else ""),
        f"- unexpected results: **{meta['unexpected']}**",
        "",
        "| case | origin | mode | expected | actual | ok | route | final code | params | report by "
        "| router calls | other model calls | tool calls |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        params = ", ".join(f"{k}={v:g}" for k, v in (r["params"] or {}).items()) or "-"
        expected = r["expected_admission"] + (f" ({r['expected_code']})" if r["expected_code"] else "")
        if r["known_failure"]:
            ok = "known failure" if not r["correct"] else "**NOW PASSES: update the file**"
        else:
            ok = "yes" if r["correct"] else "**NO**"
        lines.append(
            f"| {r['id']} | {r['origin']} | {r['mode']} | {expected} | {r['actual_admission']} | "
            f"{ok} | {r['plan_route']} | {r['actual_code'] or '-'} | {params} | "
            f"{r['report_by'] or '-'} | {r['router_calls']} | {r['other_model_calls']} | {r['tool_calls']} |"
        )
    lines += ["", "## Per case", ""]
    for r in rows:
        lines += [
            f"### {r['id']} ({r['mode']})",
            "",
            f"> {r['goal']}",
            "",
        ]
        if r["known_failure"]:
            kf = r["known_failure"]
            lines.append(f"- **known failure** ({kf['class']}): {kf['reason']}")
        elif r["status"]:
            lines.append(f"- status: {r['status']}")
        if r["router_reply"] is not None:
            lines.append(f"- router reply (stub): `{json.dumps(r['router_reply'])}`")
        lines.append(f"- route log: `{r['route_log']}`")
        for d in r["admissions"]:
            lines.append(f"- admission [{d['source']}] **{d['decision']} / {d['code']}**: {d['detail']}")
        if r["answer_head"]:
            lines.append("- answer: " + " / ".join(r["answer_head"]))
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--label", default="after")
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--out-dir", default=str(OUT))
    parser.add_argument("--only-origin", help="trace only cases of this origin (e.g. supplied)")
    parser.add_argument("--no-write", action="store_true", help="print the trace; write no files")
    args = parser.parse_args()
    _refuse_network()
    cases = load_cases(Path(args.cases))
    if args.only_origin:
        cases = [c for c in cases if c.get("origin", "supplied") == args.only_origin]
    rows = asyncio.run(run(cases))
    meta = {
        "label": args.label,
        "commit": git_head(),
        "cases": Path(os.path.relpath(args.cases, REPO)).as_posix(),
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "correct": sum(r["correct"] for r in rows),
        "total": len(rows),
        "known_failures": sum(bool(r["known_failure"]) for r in rows),
        "unexpected": sum(not r["as_documented"] for r in rows),
    }
    out = Path(args.out_dir)
    if not args.no_write:
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{args.label}.json").write_text(
            json.dumps({"meta": meta, "runs": rows}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (out / f"{args.label}.md").write_text(markdown(meta, rows) + "\n", encoding="utf-8")
    for r in rows:
        verdict = "ok   " if r["correct"] else ("KNOWN" if r["known_failure"] else "WRONG")
        if r["known_failure"] and r["correct"]:
            verdict = "NOW-PASSES"
        print(
            f"{r['id']:<44} {r['mode']:<13} expected={r['expected_admission']:<9} "
            f"actual={r['actual_admission']:<9} {verdict} "
            f"route={r['plan_route']:<13} code={r['actual_code'] or '-'}"
        )
    print(
        f"{meta['correct']}/{meta['total']} correct, {meta['known_failures']} documented known failures, "
        f"{meta['unexpected']} unexpected" + ("" if args.no_write else f" -> {out / (args.label + '.json')}")
    )
    # Exit 0 only when every run is as documented: expected results hold, known failures stay known.
    return 0 if meta["unexpected"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
