"""Embeddings, chunking, the vector store and the knowledge service (ingest, search, limits)."""

import pytest

from agentmesh_runtime.config import Settings
from agentmesh_runtime.memory import (
    InMemorySemanticMemory,
    KnowledgeService,
    LimitExceeded,
    StubEmbeddings,
    stub_backend,
)
from agentmesh_runtime.memory.chunking import chunk_document
from agentmesh_runtime.memory.seed import KNOWLEDGE_NAMESPACE, SEED_DOCUMENTS, seed_knowledge
from agentmesh_runtime.memory.store import table_name_for


def service(**overrides) -> KnowledgeService:
    settings = Settings(demo_mode=True, _env_file=None, **overrides)
    return KnowledgeService(InMemorySemanticMemory(stub_backend()), settings)


def test_stub_embeddings_are_deterministic_and_normalised() -> None:
    emb = StubEmbeddings(dim=64)
    a = emb.embed_query("rabbitmq topic exchange")
    b = emb.embed_query("rabbitmq topic exchange")
    assert a == b
    assert abs(sum(x * x for x in a) - 1.0) < 1e-6
    assert len(a) == 64


async def test_search_ranks_lexically_similar_documents_first() -> None:
    memory = InMemorySemanticMemory(StubEmbeddings())
    await memory.add(
        ["RabbitMQ topic exchange routing keys", "Next.js server components", "pgvector HNSW index"],
        [{"t": "mq"}, {"t": "next"}, {"t": "pg"}],
        namespace="k",
    )
    hits = await memory.search("how do routing keys work in RabbitMQ", k=2, namespace="k")
    assert hits[0].metadata["t"] == "mq"
    assert hits[0].score > hits[1].score
    assert await memory.count("k") == 3
    assert await memory.search("anything", namespace="other") == []
    # the relevance floor drops weak hits instead of padding the result
    assert await memory.search("routing keys in RabbitMQ", k=3, namespace="k", min_score=0.99) == []


async def test_seed_is_idempotent() -> None:
    knowledge = service()
    assert await seed_knowledge(knowledge) == len(SEED_DOCUMENTS)
    assert await seed_knowledge(knowledge) == 0
    assert await knowledge.memory.count(KNOWLEDGE_NAMESPACE) == len(SEED_DOCUMENTS)


def test_each_embedding_model_gets_its_own_table() -> None:
    a = table_name_for("fastembed:BAAI/bge-small-en-v1.5", 384)
    b = table_name_for("gemini:gemini-embedding-001:768", 768)
    assert a != b and a == table_name_for("fastembed:BAAI/bge-small-en-v1.5", 384)
    for name in (a, b, table_name_for("x" * 200, 3072)):
        assert len(name) <= 63 and name.replace("_", "").isalnum()


# ----------------------------------------------------------------- chunking

DOC = """# Cancel, budget and recovery

Intro paragraph about the three guarantees.

## Cancellation

A running run has its in-flight model call cancelled. {filler}

```python
def cancel(run_id):
    task.cancel()
```

## Budget

Every token usage report is summed and compared with the cap.
"""


def test_chunks_carry_their_heading_path_and_respect_the_size_limit() -> None:
    text = DOC.format(filler="Cancellation is cooperative and prompt. " * 40)
    chunks = chunk_document(text, chunk_chars=400, overlap_chars=60)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert all(len(c.text) <= 400 for c in chunks)
    headings = [c.heading for c in chunks]
    assert headings[0] == "Cancel, budget and recovery"
    assert "Cancel, budget and recovery > Cancellation" in headings
    assert headings[-1] == "Cancel, budget and recovery > Budget"
    # a fenced code block is never cut in half
    code = next(c for c in chunks if "def cancel" in c.text)
    assert "task.cancel()" in code.text and code.text.count("```") == 2
    # offsets point back into the source document
    budget = chunks[-1]
    assert text[budget.char_start :].startswith("Every token usage report")


def test_consecutive_chunks_in_a_section_overlap() -> None:
    sentences = [f"Sentence number {i} explains one fact about the system." for i in range(40)]
    chunks = chunk_document("# T\n\n" + "\n\n".join(sentences), chunk_chars=300, overlap_chars=80)
    assert len(chunks) > 3
    for previous, current in zip(chunks, chunks[1:], strict=False):
        lead = current.text.split("\n\n")[0]
        assert lead in previous.text  # the next chunk starts with the tail of the one before


def test_chunking_is_deterministic_and_handles_plain_text() -> None:
    text = "No headings here. " * 200
    a = chunk_document(text, chunk_chars=500, overlap_chars=50)
    assert a == chunk_document(text, chunk_chars=500, overlap_chars=50)
    assert all(c.heading == "" and len(c.text) <= 500 for c in a)
    assert chunk_document("   \n\n  ") == []


# ----------------------------------------------------------------- ingestion


async def test_ingesting_the_same_document_twice_does_not_duplicate() -> None:
    knowledge = service()
    text = "# Deploy\n\nThe gateway runs on Render.\n\n## Database\n\nPostgres with pgvector on Neon."
    first = await knowledge.ingest("Deploy guide", text, source="docs/deploy.md")
    assert first.outcome == "inserted" and first.chunks == 2
    again = await knowledge.ingest("Deploy guide", text, source="docs/deploy.md")
    assert again.outcome == "unchanged" and again.doc_hash == first.doc_hash
    assert await knowledge.memory.count(KNOWLEDGE_NAMESPACE) == 2

    edited = text + "\n\n## Broker\n\nRabbitMQ on CloudAMQP."
    changed = await knowledge.ingest("Deploy guide", edited, "docs/deploy.md")
    assert changed.outcome == "replaced" and changed.chunks == 3
    assert await knowledge.memory.count(KNOWLEDGE_NAMESPACE) == 3  # old chunks are gone, not added to
    assert (await knowledge.stats())["documents"] == 1


async def test_search_hits_carry_provenance() -> None:
    knowledge = service()
    text = "# Deploy\n\n## Database\n\nPostgres with pgvector on Neon free tier."
    await knowledge.ingest("Deploy guide", text, "docs/deploy.md")
    hits = await knowledge.search("where does postgres pgvector run")
    assert hits and hits[0].metadata["source"] == "docs/deploy.md"
    meta = hits[0].metadata
    assert meta["title"] == "Deploy guide" and meta["heading"] == "Deploy > Database"
    assert meta["chunk_index"] == 0 and meta["doc_hash"] and meta["ingested_at"].endswith("Z")
    assert hits[0].content.startswith("Deploy guide | Deploy > Database")


async def test_every_limit_is_enforced_before_anything_is_embedded() -> None:
    knowledge = service(
        knowledge_max_document_chars=500,
        knowledge_chunk_chars=100,
        knowledge_chunk_overlap_chars=0,
        knowledge_max_chunks_per_document=3,
        knowledge_max_chunks_total=4,
        knowledge_max_query_chars=20,
        knowledge_max_results=2,
    )
    with pytest.raises(LimitExceeded, match="document is 501 characters"):
        await knowledge.ingest("Big", "x" * 501)
    with pytest.raises(LimitExceeded, match="chunks"):
        paragraph = "A paragraph of about sixty characters, give or take a few."
        await knowledge.ingest("Many", "\n\n".join([paragraph] * 8))
    with pytest.raises(LimitExceeded, match="title"):
        await knowledge.ingest("t" * 201, "text")
    with pytest.raises(ValueError):
        await knowledge.ingest("", "text")
    with pytest.raises(ValueError):
        await knowledge.ingest("Empty", "   ")
    assert await knowledge.memory.count(KNOWLEDGE_NAMESPACE) == 0

    for i in range(4):
        await knowledge.ingest(f"Doc {i}", f"Short document number {i}.")
    with pytest.raises(LimitExceeded, match="knowledge base holds 4 chunks"):
        await knowledge.ingest("Doc 4", "One more.")
    # replacing an existing document does not count against the total twice
    assert (await knowledge.ingest("Doc 0", "Short document number 0, edited.")).outcome == "replaced"

    with pytest.raises(LimitExceeded, match="query"):
        await knowledge.search("q" * 21)
    with pytest.raises(ValueError):
        await knowledge.search("   ")
    assert len(await knowledge.search("short document", k=50, min_score=0.0)) == 2  # k is capped

    limits = (await knowledge.stats())["limits"]
    assert limits["max_document_chars"] == 500 and limits["max_query_chars"] == 20


async def test_relevance_floor_comes_from_the_model_unless_configured() -> None:
    assert service().min_score == stub_backend().min_score
    assert service(knowledge_min_score=0.4).min_score == 0.4
    knowledge = service(knowledge_min_score=0.9)
    await knowledge.ingest("Brokers", "RabbitMQ topic exchange and routing keys.")
    assert await knowledge.search("what is the weather in Karachi") == []  # nothing relevant: say so
    assert await knowledge.search("what is the weather in Karachi", min_score=-1.0)  # caller can override
