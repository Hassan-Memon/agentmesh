"""Measure retrieval quality for one or more embedding backends and write the report.

Usage (from services/agent-runtime):
    uv run python -m scripts.eval_retrieval                       # stub + fastembed
    uv run python -m scripts.eval_retrieval --providers stub,fastembed,gemini
    uv run python -m scripts.eval_retrieval --no-write            # print only

Writes docs/evals/retrieval-report.md and docs/evals/retrieval-report.json at the repo root.
`gemini` needs GEMINI_API_KEY (read from the environment or the repo-root .env) and makes
about 40 small embedding requests, well inside the free tier.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from agentmesh_runtime.config import Settings
from agentmesh_runtime.evals.retrieval import evaluate, load_corpus, load_golden, render_markdown
from agentmesh_runtime.memory.embeddings import _build

RUNTIME_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = RUNTIME_ROOT.parents[1]
OUT_DIR = REPO_ROOT / "docs" / "evals"


async def run(providers: list[str], k: int, write: bool) -> int:
    golden = load_golden()
    corpus = load_corpus(REPO_ROOT, golden)
    settings = Settings(demo_mode=False, _env_file=REPO_ROOT / ".env")
    reports = []
    for provider in providers:
        try:
            backend = _build(settings, provider)
        except Exception as exc:  # noqa: BLE001 - report and move on to the next backend
            print(f"skipping {provider}: {exc}", file=sys.stderr)
            continue
        print(f"evaluating {backend.model_id} ...", file=sys.stderr)
        try:
            reports.append(await evaluate(backend, corpus, golden, settings=settings, k=k))
        except Exception as exc:  # noqa: BLE001 - a quota error must not lose the other results
            print(f"skipping {provider}: {str(exc)[:300]}", file=sys.stderr)
    if not reports:
        print("no backend could be evaluated", file=sys.stderr)
        return 1

    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    markdown = render_markdown(reports, generated_at=generated_at)
    print(markdown)
    if write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / "retrieval-report.md").write_text(markdown, encoding="utf-8", newline="\n")
        (OUT_DIR / "retrieval-report.json").write_text(
            json.dumps({"generated_at": generated_at, "reports": reports}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        out = OUT_DIR.relative_to(REPO_ROOT).as_posix()
        print(f"wrote {out}/retrieval-report.(md|json)", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--providers", default="stub,fastembed", help="comma-separated embedding providers")
    parser.add_argument("--k", type=int, default=5, help="cut-off for hit/recall/nDCG")
    parser.add_argument("--no-write", action="store_true", help="print the report without writing files")
    args = parser.parse_args()
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    return asyncio.run(run(providers, args.k, not args.no_write))


if __name__ == "__main__":
    raise SystemExit(main())
