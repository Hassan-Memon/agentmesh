# pgvector and HNSW

**In one line:** pgvector adds a `vector` column type and distance operators to Postgres;
HNSW is the index type that makes nearest-neighbour search fast enough to use.

## Why vectors

An embedding model turns text into a list of floats (128 for our stub, 384 for the default
`BAAI/bge-small-en-v1.5`, 768 for Gemini as we request it) such that similar meanings land
near each other. "Retrieval" means: embed the query, find the stored vectors closest to it,
hand the matching text to the LLM as context. That is the whole of RAG. The `researcher` agent
and the `knowledge_search` tool both do it through `memory/knowledge.py` -> `memory/store.py`.

## The table

`PgVectorMemory.connect()` creates:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE kb_fastembed_baai_bge_small_en__384_3f39a1 (
  id uuid PRIMARY KEY,
  namespace text NOT NULL,
  source text NOT NULL,       -- document id (path or URL); re-ingesting it replaces it
  doc_hash text NOT NULL,     -- hash of the whole document; same hash = nothing to do
  chunk_index int NOT NULL,
  content text NOT NULL,
  metadata jsonb NOT NULL,    -- title, heading path, offsets, ingestion time
  embedding vector(384) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ... USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ... (namespace, source);
```

The dimension is part of the type: `vector(384)`. Change embedding model, change dimension,
so the table name is derived from the model id and dimension (`table_name_for` in
`store.py`): each model gets its own table, and switching models can never mix vectors that
are not comparable. `namespace` separates corpora (the knowledge base uses `knowledge`).

## Distance operators

| Operator | Distance | Use when |
| --- | --- | --- |
| `<=>` | cosine | text embeddings (direction matters, length does not) |
| `<->` | L2 (Euclidean) | embeddings that are not normalised |
| `<#>` | negative inner product | normalised vectors, fastest |

The search query in `store.py`:

```sql
SELECT id, content, metadata, 1 - (embedding <=> %s) AS score
FROM kb_... WHERE namespace = %s
ORDER BY embedding <=> %s LIMIT %s
```

`ORDER BY embedding <=> query LIMIT k` is the pattern the index accelerates. Cosine
*distance* is 0 for identical, 2 for opposite; we report `1 - distance` as similarity so
higher is better.

## Why an index at all

Without one, Postgres scans every row and computes every distance: fine for a thousand rows,
hopeless for a million. Approximate nearest-neighbour indexes trade a little recall (you
might miss the true closest vector occasionally) for orders of magnitude in speed.

## HNSW vs IVFFlat

pgvector offers two:

- **IVFFlat** clusters vectors into lists at build time; a query probes the nearest lists.
  Needs training data present when the index is built, degrades as you insert, is cheap to
  build and small in memory.
- **HNSW** (Hierarchical Navigable Small World) builds a layered graph; a query walks the
  graph greedily from the top layer down. No training step, handles inserts gracefully,
  better recall/latency trade-off, uses more memory and takes longer to build.

We chose HNSW (ADR-0004) because the corpus grows incrementally (agents keep writing
memories) and because the data is small enough that index memory is not a concern. The two
knobs, `m` (links per node, default 16) and `ef_construction` (build-time search width,
default 64), are left at defaults; raise `hnsw.ef_search` at query time for more recall.

## Filtering

`WHERE namespace = %s` combined with an ANN index is a classic trap: the index returns the
top-k *before* the filter, so a selective filter can return fewer than k rows. pgvector 0.8+
mitigates this with iterative scans; the clean fix for heavy filtering is partial indexes
per namespace or a dedicated engine with filtered search (Qdrant). For our few namespaces it
is fine.

## Fallbacks in this repo

- `InMemorySemanticMemory` does brute-force cosine in Python when `DATABASE_URL` is unset.
- `StubEmbeddings` is a hashing-trick bag-of-words: deterministic, no model, lexical overlap
  still ranks first, which is why `test_memory.py` can assert ordering. It is also the
  baseline in the retrieval evaluation: a real model has to beat it, and the default one
  does by a wide margin (hit@5 0.94 against 0.68; see `docs/evals/retrieval-report.md`).

## Try it

With compose running:

```bash
docker compose -f infra/docker-compose.yml exec postgres psql -U agentmesh -c '\dt kb_*'
# then, with the table name it printed:
docker compose -f infra/docker-compose.yml exec postgres psql -U agentmesh -c \
 "EXPLAIN ANALYZE SELECT id FROM <table> ORDER BY embedding <=> (SELECT embedding FROM <table> LIMIT 1) LIMIT 3;"
```

Look for `Index Scan using <table>_hnsw`. With a few hundred rows the planner may still
choose `Seq Scan`, because scanning is cheaper than the index at that size; that is the
planner being right, not the index being broken.
