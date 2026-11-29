# ADR-0009: Real embeddings, idempotent ingestion, and relevance that is measured

- Status: accepted
- Date: 2026-11-29

## Context and problem statement

The researcher agent retrieved from six hard-coded paragraphs embedded with a hashing trick.
It demonstrated the plumbing and nothing else: there was no way to add a document, the
"embeddings" only matched shared words, and nobody could say how good retrieval was. Three
things were missing: a real ingestion path, real embeddings at zero cost, and a number.

## Decision drivers

- Zero cost: every resource has a free option and fixed limits that keep it free.
- Ingesting the same document twice must not duplicate it or pay for embeddings again.
- Every retrieved passage must say where it came from.
- Retrieval quality is a measured number that a change can regress, and CI can catch.
- "Nothing relevant" must be a visible outcome, not four unrelated paragraphs.

## Decision outcome

**Embeddings** (`memory/embeddings.py`). Chosen by `EMBEDDINGS_PROVIDER`:

| Provider | Model | Cost and limits | Notes |
| --- | --- | --- | --- |
| `fastembed` (default) | `BAAI/bge-small-en-v1.5`, 384 dims, ONNX on CPU | Free, local, no key, no rate limit | About 70 MB, baked into the runtime image |
| `gemini` | `gemini-embedding-001` at 768 dims | Free tier, 100 texts per minute | Paced by `PacedEmbeddings` so it waits instead of failing with 429 |
| `stub` | hashed bag of words | Free, offline | Tests, `DEMO_MODE=1`, and the evaluation baseline |

Each provider returns an `EmbeddingBackend`: the embedder, its dimension, a stable model id
and the relevance floor measured for that model. **One pgvector table per model**: the table
name is derived from the model id, because vectors from different models are not comparable.
Switching provider starts a clean index; it cannot corrupt the old one.

**Ingestion** (`memory/knowledge.py`, `memory/chunking.py`). One `KnowledgeService` is used by
the API, the `knowledge_search` tool, the researcher, seeding and the evaluation.

- *Chunking* is Markdown-aware and character-bounded: split at headings, pack paragraphs up to
  900 characters, never cut a fenced code block, overlap 120 characters within a section.
- *Context in the chunk*: each chunk is stored and embedded as `title | heading path` plus its
  text, so a chunk that says "it uses HNSW" still knows what "it" is.
- *Provenance*: title, source, heading path, chunk index, character offset, document hash and
  ingestion time are stored with every chunk and returned with every hit.
- *Idempotency*: the unit is `(namespace, source)` with a hash of the whole document. Same
  hash is `unchanged` and does no embedding work. A different hash replaces every chunk of
  that source in one transaction, under an advisory lock so two concurrent ingests of the
  same document cannot interleave.

**API.** `POST /knowledge/documents`, `POST /knowledge/search`, `GET /knowledge/stats`,
`GET /tools` on the gateway, backed by `IngestDocument`, `SearchKnowledge`,
`GetKnowledgeStats`, `ListTools` in the proto. `python infra/ingest_docs.py` ingests the
repository's own docs through that public API.

**Fixed limits.** Enforced in the runtime before any embedding call, and mirrored in the
gateway DTOs so an oversized body is rejected even earlier.

| Limit | Default | Env |
| --- | ---: | --- |
| Run input | 8,000 chars | `RUN_MAX_INPUT_CHARS` |
| Document | 50,000 chars | `KNOWLEDGE_MAX_DOCUMENT_CHARS` |
| Chunks per document | 120 | `KNOWLEDGE_MAX_CHUNKS_PER_DOCUMENT` |
| Chunks in the knowledge base | 5,000 | `KNOWLEDGE_MAX_CHUNKS_TOTAL` |
| Search query | 500 chars | `KNOWLEDGE_MAX_QUERY_CHARS` |
| Search results | 10 | `KNOWLEDGE_MAX_RESULTS` |
| Embedding calls to an API provider | 90 texts / minute | `EMBEDDINGS_TEXTS_PER_MINUTE` |

A request over a limit gets gRPC `RESOURCE_EXHAUSTED` (HTTP 413) or `INVALID_ARGUMENT` (400)
with the number in the message.

**Measurement** (`evals/retrieval.py`, `evals/golden_retrieval.json`). A golden set of 34
questions over 19 documents, each with the documents that answer it. The questions are
paraphrased on purpose so that shared words are not enough. Metrics at document level: hit@1,
hit@5, recall@5, MRR, nDCG@5. Six off-topic questions calibrate the relevance floor. Results
on 2026-11-29 (full report: [docs/evals/retrieval-report.md](../evals/retrieval-report.md)):

| Embedding model | hit@1 | hit@5 | MRR | nDCG@5 | query p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| hash baseline | 0.265 | 0.676 | 0.423 | 0.406 | 3 ms |
| `bge-small-en-v1.5` (local) | 0.765 | 0.941 | 0.854 | 0.827 | 36 ms |
| `gemini-embedding-001` | 0.941 | 1.000 | 0.971 | 0.945 | 406 ms |

**Relevance floor.** Hits under the floor are dropped, so an off-topic question returns zero
hits and the agent is told the knowledge base does not cover it. The floor is per model and
comes from the evaluation: for the local model the highest off-topic top score was 0.50 and
the lowest correct one 0.61, so 0.55 rejects all six off-topic questions and keeps every
correct answer. `KNOWLEDGE_MIN_SCORE` overrides it.

**The gate.** `tests/test_evals.py` runs the golden set through the real ingestion path with
the offline baseline on every CI run and fails if the scores drop. `RUN_EMBEDDING_EVAL=1`
adds the same gate for the local model.

### Why the local model is the default

Gemini retrieves better. It is also ten times slower per query, sends document text to a
third party, and is limited to 100 texts a minute, which made ingesting 175 chunks take two
minutes. The local model is good enough to put the right document in the top five 94% of the
time, needs no key and has no quota. The switch is one environment variable, and the report
is the evidence for making it.

### Consequences

- Good: retrieval quality is a number with a regression gate, and the choice of model is a
  measured trade-off instead of a preference.
- Good: re-running ingestion is free when nothing changed.
- Bad: the golden set is 34 questions over this repository's own docs. It ranks options
  reliably at these gaps; it is not a benchmark. A real deployment needs its own set.
- Bad: vector search only. No keyword or hybrid retrieval and no reranker yet; the two
  remaining misses of the local model are the first candidates for either.
- Bad: one table per model means switching models requires re-ingesting.
- Not done: document deletion over the API, per-tenant namespaces, PDF/DOCX parsing.
