"""Knowledge service: the one door for ingesting into and searching the knowledge base.

The gRPC API, the `knowledge_search` tool, the researcher agent, the seed step and the
evaluation harness all go through this class, so limits, chunking, provenance and the
relevance floor are applied in exactly one place.

Ingestion is idempotent per document: the unit is (namespace, source). The same content is
a no-op ("unchanged"), changed content replaces every chunk of that source ("replaced").

Every limit here is fixed and configurable (config.py). Exceeding one raises LimitExceeded
before any embedding call is made, so an oversized request costs nothing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from ..config import Settings
from .chunking import chunk_document
from .store import MemoryHit, SemanticMemory

KNOWLEDGE_NAMESPACE = "knowledge"
MAX_TITLE_CHARS = 200
MAX_SOURCE_CHARS = 300


class LimitExceeded(ValueError):
    """A request is larger than a configured limit. Maps to gRPC RESOURCE_EXHAUSTED / HTTP 413."""


@dataclass(slots=True)
class IngestResult:
    source: str
    title: str
    outcome: str  # inserted | replaced | unchanged
    chunks: int
    chars: int
    doc_hash: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class KnowledgeService:
    def __init__(self, memory: SemanticMemory, settings: Settings) -> None:
        self.memory = memory
        self.settings = settings

    # ------------------------------------------------------------------ limits

    @property
    def min_score(self) -> float:
        """Relevance floor: the configured value, or the embedding model's measured default."""
        configured = self.settings.knowledge_min_score
        return configured if configured >= 0 else self.memory.backend.min_score

    def limits(self) -> dict[str, int]:
        s = self.settings
        return {
            "max_document_chars": s.knowledge_max_document_chars,
            "max_chunks_per_document": s.knowledge_max_chunks_per_document,
            "max_chunks_total": s.knowledge_max_chunks_total,
            "max_query_chars": s.knowledge_max_query_chars,
            "max_results": s.knowledge_max_results,
            "chunk_chars": s.knowledge_chunk_chars,
            "chunk_overlap_chars": s.knowledge_chunk_overlap_chars,
            "max_title_chars": MAX_TITLE_CHARS,
        }

    # ------------------------------------------------------------------ ingest

    async def ingest(
        self, title: str, text: str, source: str = "", namespace: str = KNOWLEDGE_NAMESPACE
    ) -> IngestResult:
        s = self.settings
        title = re.sub(r"\s+", " ", title or "").strip()
        text = (text or "").replace("\r\n", "\n").strip()
        if not title:
            raise ValueError("title is required")
        if len(title) > MAX_TITLE_CHARS:
            raise LimitExceeded(f"title is {len(title)} characters; the limit is {MAX_TITLE_CHARS}")
        if not text:
            raise ValueError("text is required")
        if len(text) > s.knowledge_max_document_chars:
            raise LimitExceeded(
                f"document is {len(text)} characters; the limit is {s.knowledge_max_document_chars}"
            )
        source = (source or "").strip() or f"upload://{_slug(title)}"
        if len(source) > MAX_SOURCE_CHARS:
            raise LimitExceeded(f"source is {len(source)} characters; the limit is {MAX_SOURCE_CHARS}")

        chunks = chunk_document(
            text, chunk_chars=s.knowledge_chunk_chars, overlap_chars=s.knowledge_chunk_overlap_chars
        )
        if not chunks:
            raise ValueError("document has no content to index")
        if len(chunks) > s.knowledge_max_chunks_per_document:
            limit = s.knowledge_max_chunks_per_document
            raise LimitExceeded(f"document splits into {len(chunks)} chunks; the limit is {limit}")
        existing_total = await self.memory.count(namespace)
        existing_here = await self.memory.count_source(namespace, source)
        if existing_total - existing_here + len(chunks) > s.knowledge_max_chunks_total:
            raise LimitExceeded(
                f"knowledge base holds {existing_total} chunks; adding {len(chunks)} would pass the limit "
                f"of {s.knowledge_max_chunks_total}"
            )

        # The hash covers everything that changes the stored chunks, so changing the chunk
        # size re-indexes a document even when its text is the same.
        doc_hash = hashlib.sha256(
            f"{title}\n{s.knowledge_chunk_chars}:{s.knowledge_chunk_overlap_chars}\n{text}".encode()
        ).hexdigest()[:32]
        ingested_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        # Each chunk is stored and embedded with its title and heading in front: a chunk that
        # says "it uses HNSW" is only findable if the vector also knows what "it" is.
        texts = [f"{title} | {c.heading}\n{c.text}" if c.heading else f"{title}\n{c.text}" for c in chunks]
        metadatas = [
            {
                "title": title,
                "source": source,
                "heading": c.heading,
                "chunk_index": c.index,
                "chunk_count": len(chunks),
                "char_start": c.char_start,
                "ingested_at": ingested_at,
            }
            for c in chunks
        ]
        outcome = await self.memory.replace_document(namespace, source, doc_hash, texts, metadatas)
        return IngestResult(source, title, outcome, len(chunks), len(text), doc_hash)

    # ------------------------------------------------------------------ search

    async def search(
        self,
        query: str,
        k: int | None = None,
        min_score: float | None = None,
        namespace: str = KNOWLEDGE_NAMESPACE,
    ) -> list[MemoryHit]:
        s = self.settings
        query = re.sub(r"\s+", " ", query or "").strip()
        if not query:
            raise ValueError("query is required")
        if len(query) > s.knowledge_max_query_chars:
            limit = s.knowledge_max_query_chars
            raise LimitExceeded(f"query is {len(query)} characters; the limit is {limit}")
        k = max(1, min(int(k or 4), s.knowledge_max_results))
        floor = self.min_score if min_score is None else float(min_score)
        return await self.memory.search(query, k=k, namespace=namespace, min_score=floor)

    async def stats(self, namespace: str = KNOWLEDGE_NAMESPACE) -> dict[str, Any]:
        backend = self.memory.backend
        return {
            "namespace": namespace,
            "documents": await self.memory.count_documents(namespace),
            "chunks": await self.memory.count(namespace),
            "embedding_model": backend.model_id,
            "embedding_dim": backend.dim,
            "min_score": self.min_score,
            "store": type(self.memory).__name__,
            "limits": self.limits(),
        }


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "document"
