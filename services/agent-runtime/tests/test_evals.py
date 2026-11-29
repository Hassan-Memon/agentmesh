"""The retrieval metrics, the evaluation gate, and the embedding rate limiter.

The gate runs the real golden set through the real ingestion path with the offline hash
embedder, so it needs no model and no network. It protects the pipeline (chunking, titles,
ranking, collapse-to-document): if a change there lowers the baseline, the build fails.
Neural backends are measured by `scripts/eval_retrieval.py` and recorded in
docs/evals/retrieval-report.md; set RUN_EMBEDDING_EVAL=1 to gate on the local model too.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

from agentmesh_runtime.evals.retrieval import (
    best_floor,
    collapse_to_documents,
    evaluate,
    floor_sweep,
    hit_at_k,
    load_corpus,
    load_golden,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
    render_markdown,
)
from agentmesh_runtime.memory.embeddings import PacedEmbeddings, StubEmbeddings, stub_backend

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_metrics_on_a_hand_checked_ranking() -> None:
    ranked = ["a", "x", "b", "y", "z"]
    relevant = {"a", "b", "c"}
    assert hit_at_k(ranked, relevant, 1) == 1.0
    assert hit_at_k(["x", "a"], relevant, 1) == 0.0
    assert recall_at_k(ranked, relevant, 5) == pytest.approx(2 / 3)
    assert recall_at_k(ranked, relevant, 2) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x", "y", "b"], relevant) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x", "y"], relevant) == 0.0
    # DCG = 1/log2(2) + 1/log2(4); ideal for 3 relevant in 5 = 1/log2(2) + 1/log2(3) + 1/log2(4)
    expected = (1 + 0.5) / (1 + 1 / math.log2(3) + 0.5)
    assert ndcg_at_k(ranked, relevant, 5) == pytest.approx(expected)
    assert ndcg_at_k(["a", "b", "c"], relevant, 5) == pytest.approx(1.0)
    assert ndcg_at_k(ranked, set(), 5) == 0.0


def test_chunk_ranking_collapses_to_documents_at_best_position() -> None:
    assert collapse_to_documents(["a", "a", "b", "a", "c", "b"]) == ["a", "b", "c"]


def test_floor_sweep_finds_the_threshold_that_separates_on_and_off_topic() -> None:
    sweep = floor_sweep(correct=[0.70, 0.75, 0.80], unanswerable=[0.40, 0.45, 0.50])
    best = best_floor({"floor_sweep": sweep})
    assert best is not None and 0.50 < best["floor"] <= 0.70
    assert best["unanswerable_rejected"] == 1.0 and best["correct_kept"] == 1.0
    assert floor_sweep([], [0.1]) == []


def test_golden_set_is_consistent_with_the_repo() -> None:
    golden = load_golden()
    assert len(golden.queries) >= 30 and len(golden.unanswerable) >= 5
    for source in golden.corpus:
        assert (REPO_ROOT / source).is_file(), f"golden corpus file is missing: {source}"
    assert all(relevant for _, relevant in golden.queries)
    assert len({q for q, _ in golden.queries}) == len(golden.queries)


async def test_evaluation_gate_hash_baseline_does_not_regress() -> None:
    golden = load_golden()
    report = await evaluate(stub_backend(), load_corpus(REPO_ROOT, golden), golden)
    # Recorded on 2026-11-29: hit@5 0.676, MRR 0.423, nDCG@5 0.406. The gate sits a little
    # below so an unrelated doc edit does not fail the build, but a broken chunker does.
    assert report["hit@5"] >= 0.60, report["misses"]
    assert report["mrr"] >= 0.36
    assert report["ndcg@5"] >= 0.34
    assert report["documents"] == len(golden.corpus) and report["chunks"] > report["documents"]
    markdown = render_markdown([report], generated_at="test")
    assert "| `stub:hash-128` |" in markdown and "## Misses" in markdown


@pytest.mark.skipif(os.environ.get("RUN_EMBEDDING_EVAL") != "1", reason="set RUN_EMBEDDING_EVAL=1")
async def test_evaluation_gate_local_model() -> None:
    from agentmesh_runtime.config import Settings
    from agentmesh_runtime.memory.embeddings import _build

    golden = load_golden()
    backend = _build(Settings(demo_mode=False, _env_file=None), "fastembed")
    report = await evaluate(backend, load_corpus(REPO_ROOT, golden), golden)
    # Recorded on 2026-11-29: hit@1 0.765, hit@5 0.941, MRR 0.854, nDCG@5 0.827.
    assert report["hit@1"] >= 0.70 and report["hit@5"] >= 0.90 and report["mrr"] >= 0.80
    # the configured floor rejects every off-topic question and keeps every correct answer
    assert report["top_score_unanswerable_max"] < backend.min_score < report["top_score_correct_min"]


def test_paced_embeddings_wait_instead_of_exceeding_the_quota() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    paced = PacedEmbeddings(StubEmbeddings(dim=8), 10, window_seconds=60.0, clock=lambda: now[0], sleep=sleep)
    assert len(paced.embed_documents([f"text {i}" for i in range(10)])) == 10
    assert sleeps == []  # the first 10 fit in the window
    paced.embed_query("one more")  # the 11th has to wait for the window to move on
    assert sleeps and sum(sleeps) == pytest.approx(60.0)
    sleeps.clear()
    assert len(paced.embed_documents([f"text {i}" for i in range(25)])) == 25  # split into batches of 10
    assert sum(sleeps) >= 120.0
