"""Retrieval evaluation: does the knowledge base return the right documents?

"The demo looked right" is not a measurement. This module scores retrieval against a
golden set (golden_retrieval.json): questions written the way a user asks them, each with
the documents that answer it. The same harness runs any embedding backend through the
real ingestion path (chunking, titles, provenance), so a number here describes the system
as deployed, not a notebook.

Metrics, all at document level (chunks are collapsed to their source, best chunk first):

* hit@1     the top document is relevant. What a single-citation answer depends on.
* hit@k     at least one relevant document in the top k. Whether the model had a chance.
* recall@k  share of the relevant documents found in the top k.
* MRR       1 / rank of the first relevant document, averaged. Rewards ranking it early.
* nDCG@k    rank-discounted gain against the ideal ordering. Rewards ranking all of them early.

The relevance floor is calibrated from the same run: the golden set also holds questions
the corpus cannot answer. A good floor rejects those while keeping the answerable ones;
`floor_sweep` reports both rates per threshold so the trade-off is chosen, not guessed.
"""

from __future__ import annotations

import json
import math
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from ..memory.embeddings import EmbeddingBackend
from ..memory.knowledge import KnowledgeService
from ..memory.store import InMemorySemanticMemory

GOLDEN_PATH = Path(__file__).with_name("golden_retrieval.json")
EVAL_NAMESPACE = "eval"
# Chunks fetched per query before collapsing to documents: several chunks of one document
# can outrank the first chunk of the next, so fetch more chunks than documents wanted.
CHUNKS_PER_QUERY = 20


# ----------------------------------------------------------------- metrics (pure functions)


def hit_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    return 1.0 if any(doc in relevant for doc in ranked[:k]) else 0.0


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    for rank, doc in enumerate(ranked, start=1):
        if doc in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    """Binary-gain nDCG: DCG of this ranking divided by the DCG of a perfect one."""
    dcg = sum(1.0 / math.log2(rank + 1) for rank, doc in enumerate(ranked[:k], start=1) if doc in relevant)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else 0.0


def collapse_to_documents(sources: list[str]) -> list[str]:
    """Chunk ranking -> document ranking: each source once, at its best chunk's position."""
    seen: dict[str, None] = {}
    for source in sources:
        seen.setdefault(source, None)
    return list(seen)


# ----------------------------------------------------------------- data


@dataclass(slots=True)
class GoldenSet:
    corpus: list[str]
    queries: list[tuple[str, set[str]]]
    unanswerable: list[str]


def load_golden(path: Path = GOLDEN_PATH) -> GoldenSet:
    raw = json.loads(path.read_text(encoding="utf-8"))
    corpus = list(raw["corpus"])
    queries = [(item["q"], set(item["relevant"])) for item in raw["queries"]]
    for question, relevant in queries:
        missing = relevant - set(corpus)
        if missing:
            raise ValueError(f"golden query {question!r} points at documents outside the corpus: {missing}")
    return GoldenSet(corpus, queries, list(raw.get("unanswerable", [])))


def load_corpus(repo_root: Path, golden: GoldenSet) -> list[tuple[str, str, str]]:
    """[(source, title, text)] for every corpus document. The title is the first heading."""
    documents = []
    for source in golden.corpus:
        text = (repo_root / source).read_text(encoding="utf-8")
        first = next((line for line in text.splitlines() if line.startswith("# ")), source)
        documents.append((source, first.lstrip("# ").strip()[:200], text))
    return documents


# ----------------------------------------------------------------- evaluation


async def evaluate(
    backend: EmbeddingBackend,
    corpus: list[tuple[str, str, str]],
    golden: GoldenSet,
    *,
    settings: Settings | None = None,
    k: int = 5,
) -> dict[str, Any]:
    """Ingest the corpus with `backend`, run every golden query, return the metrics."""
    settings = settings or Settings(demo_mode=True, _env_file=None)
    # The harness needs unfiltered rankings (the floor is what it is measuring) and more
    # chunks per query than the API allows a caller.
    settings = settings.model_copy(update={"knowledge_max_results": CHUNKS_PER_QUERY})
    knowledge = KnowledgeService(InMemorySemanticMemory(backend), settings)

    started = time.perf_counter()
    chunks = 0
    for source, title, text in corpus:
        chunks += (await knowledge.ingest(title, text, source=source, namespace=EVAL_NAMESPACE)).chunks
    ingest_seconds = time.perf_counter() - started

    async def ranked_for(question: str) -> tuple[list[str], float, float]:
        t0 = time.perf_counter()
        hits = await knowledge.search(question, k=CHUNKS_PER_QUERY, min_score=-1.0, namespace=EVAL_NAMESPACE)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        documents = collapse_to_documents([str(h.metadata.get("source", "")) for h in hits])
        return documents, (hits[0].score if hits else 0.0), elapsed_ms

    per_query = []
    for question, relevant in golden.queries:
        ranked, top_score, elapsed_ms = await ranked_for(question)
        per_query.append(
            {
                "q": question,
                "top": ranked[:3],
                "top_score": round(top_score, 4),
                "hit@1": hit_at_k(ranked, relevant, 1),
                f"hit@{k}": hit_at_k(ranked, relevant, k),
                f"recall@{k}": recall_at_k(ranked, relevant, k),
                "rr": reciprocal_rank(ranked, relevant),
                f"ndcg@{k}": ndcg_at_k(ranked, relevant, k),
                "ms": elapsed_ms,
            }
        )
    unanswerable_scores = [round((await ranked_for(q))[1], 4) for q in golden.unanswerable]
    # For calibration only the *correct* top hits count as "answerable" scores: a confident
    # wrong hit is not something the floor should be tuned to keep.
    correct_scores = [row["top_score"] for row in per_query if row["hit@1"]]

    def mean(key: str) -> float:
        return round(statistics.fmean(row[key] for row in per_query), 4)

    latencies = sorted(row["ms"] for row in per_query)
    return {
        "model": backend.model_id,
        "dim": backend.dim,
        "documents": len(corpus),
        "chunks": chunks,
        "queries": len(per_query),
        "k": k,
        "hit@1": mean("hit@1"),
        f"hit@{k}": mean(f"hit@{k}"),
        f"recall@{k}": mean(f"recall@{k}"),
        "mrr": mean("rr"),
        f"ndcg@{k}": mean(f"ndcg@{k}"),
        "ingest_seconds": round(ingest_seconds, 2),
        "query_ms_p50": round(latencies[len(latencies) // 2], 1),
        "query_ms_max": round(latencies[-1], 1),
        "default_min_score": backend.min_score,
        "floor_sweep": floor_sweep(correct_scores, unanswerable_scores),
        "top_score_correct_min": min(correct_scores, default=0.0),
        "top_score_unanswerable_max": max(unanswerable_scores, default=0.0),
        "misses": [{"q": row["q"], "top": row["top"]} for row in per_query if not row[f"hit@{k}"]],
        "per_query": per_query,
    }


def floor_sweep(correct: list[float], unanswerable: list[float]) -> list[dict[str, float]]:
    """For each candidate floor: share of off-topic questions rejected, share of correct answers kept."""
    if not correct or not unanswerable:
        return []
    low = min(*correct, *unanswerable)
    high = max(*correct, *unanswerable)
    steps = 12
    rows = []
    for i in range(steps + 1):
        floor = round(low + (high - low) * i / steps, 3)
        rows.append(
            {
                "floor": floor,
                "unanswerable_rejected": round(sum(s < floor for s in unanswerable) / len(unanswerable), 3),
                "correct_kept": round(sum(s >= floor for s in correct) / len(correct), 3),
            }
        )
    return rows


def best_floor(report: dict[str, Any]) -> dict[str, float] | None:
    """The floor that rejects the most off-topic questions while keeping the most correct answers."""
    sweep = report.get("floor_sweep") or []
    if not sweep:
        return None
    return max(sweep, key=lambda r: (r["unanswerable_rejected"] + r["correct_kept"], r["correct_kept"]))


# ----------------------------------------------------------------- report


def render_markdown(reports: list[dict[str, Any]], *, generated_at: str) -> str:
    k = reports[0]["k"]
    first = reports[0]
    lines = [
        "# Retrieval evaluation report",
        "",
        f"Generated {generated_at} by `uv run python -m scripts.eval_retrieval` "
        "(services/agent-runtime). Do not edit by hand; re-run the script.",
        "",
        f"**Corpus:** {first['documents']} documents from `docs/` ({first['chunks']} chunks after "
        "chunking). **Golden set:** "
        f"{first['queries']} questions with their relevant documents, plus off-topic questions for "
        "calibrating the relevance floor "
        "(`agentmesh_runtime/evals/golden_retrieval.json`). Every backend goes through the same "
        "ingestion path as production: same chunker, same title-prefixed chunks.",
        "",
        "## Results",
        "",
        f"| Embedding model | dim | hit@1 | hit@{k} | recall@{k} | MRR | nDCG@{k} | query p50 | ingest |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in reports:
        lines.append(
            f"| `{r['model']}` | {r['dim']} | {r['hit@1']:.3f} | {r[f'hit@{k}']:.3f} | "
            f"{r[f'recall@{k}']:.3f} | {r['mrr']:.3f} | {r[f'ndcg@{k}']:.3f} | "
            f"{r['query_ms_p50']} ms | {r['ingest_seconds']} s |"
        )
    lines += [
        "",
        "Metrics are at document level: the chunk ranking is collapsed to one entry per source "
        "document, at its best chunk's position. hit@1 is whether the top document is relevant; "
        f"hit@{k} whether any of the top {k} is; recall@{k} the share of relevant documents found; "
        "MRR and nDCG reward ranking them early. Latency is embedding the query plus an exact "
        "in-memory scan, on this machine.",
        "",
        "## Relevance floor",
        "",
        "Similarity scores are not comparable across models, so each model needs its own floor. "
        "The table shows, per model, the highest top-1 score an off-topic question reached, the "
        "lowest top-1 score among correctly answered questions, and the floor that best separates "
        "them.",
        "",
        "| Embedding model | off-topic max | correct min | best floor | off-topic rejected | correct kept "
        "| configured default |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in reports:
        best = best_floor(r) or {"floor": 0.0, "unanswerable_rejected": 0.0, "correct_kept": 0.0}
        lines.append(
            f"| `{r['model']}` | {r['top_score_unanswerable_max']:.3f} | {r['top_score_correct_min']:.3f} | "
            f"{best['floor']:.3f} | {best['unanswerable_rejected']:.0%} | {best['correct_kept']:.0%} | "
            f"{r['default_min_score']} |"
        )
    lines += ["", "## Misses", ""]
    for r in reports:
        lines.append(
            f"**`{r['model']}`**: {len(r['misses'])} of {r['queries']} questions had no relevant "
            f"document in the top {k}."
        )
        lines.append("")
        for miss in r["misses"]:
            got = ", ".join(f"`{Path(s).name}`" for s in miss["top"]) or "nothing"
            lines.append(f'- "{miss["q"]}" returned {got}')
        if r["misses"]:
            lines.append("")
    lines += [
        "## How to read this",
        "",
        "- The hash baseline only matches shared words. The questions are paraphrased on purpose, "
        "so it is the floor any real model has to clear, and the gap is the value of real embeddings.",
        "- A miss list is the work queue: each line is a question the system would answer without "
        "the right document in front of the model.",
        "- `tests/test_evals.py` fails the build if the baseline drops below its recorded scores, so "
        "a change to chunking or ingestion that hurts retrieval is caught before it ships.",
        "",
    ]
    return "\n".join(lines)
