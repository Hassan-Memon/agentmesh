"""Run the lead agent's task suite against one model configuration and write a report.

Usage (from services/agent-runtime; model roles come from the environment / .env):

    # offline baseline, no keys, no network
    uv run python -m scripts.eval_tasks --label stub --demo

    # two real models, by configuration only
    MODEL_LEAD=groq:openai/gpt-oss-120b MODEL_SPECIALIST=groq:openai/gpt-oss-20b \
        uv run python -m scripts.eval_tasks --label groq-120b-20b
    MODEL_LEAD=anthropic:claude-opus-5-5 MODEL_SPECIALIST=anthropic:claude-haiku-5-5 \
        uv run python -m scripts.eval_tasks --label claude-opus-haiku --max-cost-usd 0.50

Writes docs/evals/tasks/<label>.json (summary + per-task rows) and, with --traces, one JSONL
event trace per task under docs/evals/tasks/traces/<label>/. `--compare` rebuilds
docs/evals/tasks-report.md from every <label>.json present.

Real models spend real money and quota: every run is capped (--max-cost-usd per task, plus
the token cap from RUN_MAX_TOTAL_TOKENS) and a model with no price profile is reported as
unpriced, not as free.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from agentmesh_runtime.bootstrap import build_runtime
from agentmesh_runtime.config import Settings
from agentmesh_runtime.evals.tasks import load_suite, result_rows, run_suite, score, summarize

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "docs" / "evals" / "tasks"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--label", help="name of this configuration in the report")
    parser.add_argument("--demo", action="store_true", help="force DEMO_MODE (stub models, offline)")
    parser.add_argument("--router", choices=["off", "deterministic", "model"], help="override LEAD_ROUTER")
    parser.add_argument("--tasks", default="", help="comma-separated task ids (default: all)")
    parser.add_argument("--max-cost-usd", type=float, default=0.0, help="per-task cost cap (0 = none)")
    parser.add_argument("--traces", action="store_true", help="write one JSONL event trace per task")
    parser.add_argument("--compare", action="store_true", help="only rebuild tasks-report.md")
    parser.add_argument(
        "--rescore", action="store_true", help="grade the saved traces of --label again; calls no model"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.rescore:
        if not args.label:
            parser.error("--rescore needs --label")
        rescore(args.label)
    elif not args.compare:
        if not args.label:
            parser.error("--label is required unless --compare")
        asyncio.run(run(args))
    write_comparison()
    return 0


async def run(args: argparse.Namespace) -> None:
    overrides: dict = {"demo_mode": True} if args.demo else {}
    if args.router:
        overrides["lead_router"] = args.router
    # The repo keeps .env at its root; variables set in the shell still win over the file.
    settings = Settings(_env_file=REPO / ".env", **overrides)
    runtime = await build_runtime(settings, offline=True)
    try:
        only = [t for t in args.tasks.split(",") if t] or None
        report = await run_suite(runtime.engine, only=only, max_cost_usd=args.max_cost_usd)
    finally:
        await runtime.close()

    results = report["results"]
    OUT.mkdir(parents=True, exist_ok=True)
    doc = {
        "label": args.label,
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "models": runtime.engine.deps.models.describe(),
        "demo_mode": settings.demo_mode,
        "lead_router": settings.lead_router,
        "summary": report["summary"],
        "tasks": result_rows(results),
    }
    (OUT / f"{args.label}.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    if args.traces:
        trace_dir = OUT / "traces" / args.label
        trace_dir.mkdir(parents=True, exist_ok=True)
        for r in results:
            lines = [json.dumps(e, default=str) for e in r.trace]
            (trace_dir / f"{r.id}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    s = report["summary"]
    print(
        f"{args.label}: {s['passed']}/{s['tasks']} passed {s['by_category']}, "
        f"{s['total_tokens']} tokens, ${s['cost_usd']} (+{s['unpriced_calls']} unpriced calls), "
        f"p50 {s['latency_p50_s']} s"
    )
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        detail = "" if r.passed else f"  missing={r.missing} verified={r.verified} {r.error[:160]}"
        print(f"  {mark} {r.id:<20} {r.status:<16} {r.total_tokens:>6} tok {r.latency_s:>6.1f}s{detail}")


def rescore(label: str) -> None:
    """Rebuild <label>.json from its saved traces with the current suite and grader."""
    path, trace_dir = OUT / f"{label}.json", OUT / "traces" / label
    doc = json.loads(path.read_text(encoding="utf-8"))
    suite = load_suite()
    tolerance = float(suite.get("tolerance", 1e-3))
    results = []
    for task in suite["tasks"]:
        trace = trace_dir / f"{task['id']}.jsonl"
        if trace.exists():
            events = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line]
            results.append(score(task, events, tolerance))
    doc.update(summary=summarize(results), tasks=result_rows(results), rescored=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    s = doc["summary"]
    print(f"{label}: rescored {s['tasks']} trace(s), {s['passed']} passed")


def write_comparison() -> None:
    docs = sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in OUT.glob("*.json")),
        key=lambda d: (not d.get("demo_mode"), d["label"]),
    )
    if not docs:
        return
    task_ids = [t["id"] for t in docs[0]["tasks"]]
    lines = [
        "# Lead agent task suite",
        "",
        "Generated by `scripts/eval_tasks.py` from `agentmesh_runtime/evals/engineering_tasks.json`.",
        "A task passes when the run completes, every expected number is on the shared board within",
        "0.1% and the independent verification reports no failure. Same code for every row; only",
        "the model configuration (`MODEL_LEAD`, `MODEL_SPECIALIST`) changes.",
        "",
        "| Configuration | Lead | Specialist | Passed | Plans: script / router / lead model "
        "| Model calls (large model) | Tokens (large model) | No-model tasks | Abstained | Cost (USD) "
        "| p50 latency | Direct share |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for d in docs:
        s, roles = d["summary"], {m["role"]: ", ".join(m["chain"]) for m in d["models"]}
        cats = s.get("by_category", {})
        pr = s.get("plan_routes")
        # Runs recorded before the route step existed carry no route: every plan was the lead's.
        plans = (
            f"{pr['script']} / {pr['script-router']} / {pr['model']}"
            if pr and sum(pr.values())
            else "0 / 0 / all"
        )
        cost = f"{s['cost_usd']:.4f}" + (
            f" + {s['unpriced_calls']} unpriced calls" if s["unpriced_calls"] else ""
        )
        lines.append(
            f"| {d['label']} ({d['date']}) | `{roles.get('lead')}` | `{roles.get('specialist')}` "
            f"| {s['passed']}/{s['tasks']} ({', '.join(f'{c} {v}' for c, v in cats.items())}) "
            f"| {plans} | {s['model_calls']} ({s.get('large_model_calls', 'n/a')}) "
            f"| {s['total_tokens']} ({s.get('large_model_tokens', 'n/a')}) "
            f"| {s.get('zero_model_tasks', 'n/a')} "
            # Runs recorded before the admission gate (ADR-0012) have no abstain path.
            f"| {s.get('abstained', 'n/a (pre-gate)')} "
            f"| {cost} | {s['latency_p50_s']} s | {s['direct_route_share']:.0%} |"
        )
    lines += [
        "",
        "## Per task",
        "",
        "| Task | " + " | ".join(d["label"] for d in docs) + " |",
        "|---|" + "---|" * len(docs),
    ]
    for tid in task_ids:
        cells = []
        for d in docs:
            row = next((t for t in d["tasks"] if t["id"] == tid), None)
            if row is None:
                cells.append("-")
            elif row.get("plan_route") == "abstain":
                cells.append("**abstain** (admission gate; no answer)")
            elif row["passed"]:
                how = f"{row['plan_route']}, " if row.get("plan_route") else ""
                cells.append(f"pass ({how}{row['model_calls']} calls, {row['total_tokens']} tok)")
            else:
                why = f"missing {row['missing']}" if row["missing"] else (row["error"] or row["status"])
                cells.append(f"**fail**: {str(why)[:90]}")
        lines.append(f"| {tid} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Plans: who made the plan. script = a prepared workflow matched the goal (no model); router =",
        "the small router model picked a prepared workflow; lead model = the large model planned.",
        "Model calls / tokens (large model): the total, and in brackets the share that went to the",
        "model configured as lead, whichever role called it.",
        "No-model tasks: tasks completed and verified without a single model call.",
        "Direct share: delegated tasks the runtime answered with the calculator and no model call.",
        "Unpriced calls: calls to a model with no price profile; counted in tokens, never as $0.",
        "Traces: `docs/evals/tasks/traces/<configuration>/<task>.jsonl` (every RunEvent).",
        "",
    ]
    (REPO / "docs" / "evals" / "tasks-report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
