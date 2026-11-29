"""Vector stores behind one small interface.

PgVectorMemory keeps semantic memory in the same Postgres that holds the LangGraph
checkpoints (one database to run, one free tier to sign up for). It uses an HNSW index
with cosine distance; see docs/learn/03-concepts/pgvector-and-hnsw.md for why HNSW over
IVFFlat at this scale. InMemorySemanticMemory is the zero-dependency fallback.

Two rules keep the index honest:

* One table per embedding model. Vectors from different models are not comparable (and
  often differ in dimension), so the table name is derived from the model id. Switching
  EMBEDDINGS_PROVIDER starts a clean index instead of corrupting the old one.
* Documents are replaced, not appended. `replace_document` is keyed by (namespace, source)
  and carries a hash of the whole document: the same content is a no-op, changed content
  swaps every chunk in one transaction. Ingesting twice never duplicates.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.embeddings import Embeddings

from ..config import Settings
from .embeddings import EmbeddingBackend

log = logging.getLogger(__name__)

ReplaceOutcome = Literal["inserted", "replaced", "unchanged"]


@dataclass(slots=True)
class MemoryHit:
    id: str
    content: str
    score: float  # cosine similarity in [-1, 1]; higher is better
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "content": self.content,
            "score": round(self.score, 4),
            "metadata": self.metadata,
        }


def _as_backend(embeddings: Embeddings | EmbeddingBackend) -> EmbeddingBackend:
    if isinstance(embeddings, EmbeddingBackend):
        return embeddings
    dim = len(embeddings.embed_query("dimension probe"))
    return EmbeddingBackend(embeddings, dim, f"{type(embeddings).__name__.lower()}:{dim}", min_score=0.0)


class SemanticMemory(ABC):
    def __init__(self, embeddings: Embeddings | EmbeddingBackend) -> None:
        self.backend = _as_backend(embeddings)
        self.embeddings = self.backend.embeddings

    @abstractmethod
    async def add(
        self, texts: list[str], metadatas: list[dict[str, Any]] | None = None, namespace: str = "default"
    ) -> list[str]: ...

    @abstractmethod
    async def replace_document(
        self,
        namespace: str,
        source: str,
        doc_hash: str,
        texts: list[str],
        metadatas: list[dict[str, Any]],
    ) -> ReplaceOutcome:
        """Make `texts` the complete set of chunks for (namespace, source)."""

    @abstractmethod
    async def search(
        self, query: str, k: int = 4, namespace: str = "default", min_score: float | None = None
    ) -> list[MemoryHit]: ...

    @abstractmethod
    async def count(self, namespace: str = "default") -> int: ...

    @abstractmethod
    async def count_documents(self, namespace: str = "default") -> int: ...

    @abstractmethod
    async def count_source(self, namespace: str, source: str) -> int: ...

    async def close(self) -> None:
        return None

    # Embedding is CPU or network bound; keep it off the event loop so a long ingest does
    # not stall every other run's stream.
    async def _embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embeddings.embed_documents, texts)

    async def _embed_query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.embeddings.embed_query, text)


class InMemorySemanticMemory(SemanticMemory):
    def __init__(self, embeddings: Embeddings | EmbeddingBackend) -> None:
        super().__init__(embeddings)
        # (id, namespace, vector, text, metadata)
        self._rows: list[tuple[str, str, list[float], str, dict[str, Any]]] = []

    async def add(
        self, texts: list[str], metadatas: list[dict[str, Any]] | None = None, namespace: str = "default"
    ) -> list[str]:
        vectors = await self._embed_documents(texts)
        ids: list[str] = []
        for i, (text, vec) in enumerate(zip(texts, vectors, strict=True)):
            row_id = str(uuid.uuid4())
            meta = (metadatas or [{}] * len(texts))[i]
            self._rows.append((row_id, namespace, vec, text, meta))
            ids.append(row_id)
        return ids

    async def replace_document(
        self,
        namespace: str,
        source: str,
        doc_hash: str,
        texts: list[str],
        metadatas: list[dict[str, Any]],
    ) -> ReplaceOutcome:
        existing = [r for r in self._rows if r[1] == namespace and r[4].get("source") == source]
        if existing and all(r[4].get("doc_hash") == doc_hash for r in existing):
            return "unchanged"
        vectors = await self._embed_documents(texts)
        self._rows = [r for r in self._rows if not (r[1] == namespace and r[4].get("source") == source)]
        for text, vec, meta in zip(texts, vectors, metadatas, strict=True):
            self._rows.append(
                (str(uuid.uuid4()), namespace, vec, text, {**meta, "source": source, "doc_hash": doc_hash})
            )
        return "replaced" if existing else "inserted"

    async def search(
        self, query: str, k: int = 4, namespace: str = "default", min_score: float | None = None
    ) -> list[MemoryHit]:
        q = await self._embed_query(query)
        scored = [
            MemoryHit(id=rid, content=text, score=_cosine(q, vec), metadata=meta)
            for rid, ns, vec, text, meta in self._rows
            if ns == namespace
        ]
        scored.sort(key=lambda h: h.score, reverse=True)
        if min_score is not None:
            scored = [h for h in scored if h.score >= min_score]
        return scored[:k]

    async def count(self, namespace: str = "default") -> int:
        return sum(1 for r in self._rows if r[1] == namespace)

    async def count_documents(self, namespace: str = "default") -> int:
        return len({r[4].get("source") or r[0] for r in self._rows if r[1] == namespace})

    async def count_source(self, namespace: str, source: str) -> int:
        return sum(1 for r in self._rows if r[1] == namespace and r[4].get("source") == source)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def table_name_for(model_id: str, dim: int) -> str:
    """A valid, stable Postgres identifier per embedding model (max 63 bytes)."""
    slug = re.sub(r"[^a-z0-9]+", "_", model_id.lower()).strip("_")[:28]
    digest = hashlib.sha256(f"{model_id}:{dim}".encode()).hexdigest()[:6]
    return f"kb_{slug}_{dim}_{digest}"


class PgVectorMemory(SemanticMemory):
    """pgvector-backed store using a small psycopg 3 async pool."""

    def __init__(self, embeddings: Embeddings | EmbeddingBackend, conninfo: str) -> None:
        super().__init__(embeddings)
        self.dim = self.backend.dim
        self.table = table_name_for(self.backend.model_id, self.dim)
        self._conninfo = conninfo
        self._pool: Any = None

    async def connect(self) -> None:
        import psycopg
        from pgvector.psycopg import register_vector_async
        from psycopg_pool import AsyncConnectionPool

        # The extension must exist before a pooled connection can register the vector type.
        async with await psycopg.AsyncConnection.connect(self._conninfo, autocommit=True) as conn:
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")

        async def configure(conn: Any) -> None:
            await register_vector_async(conn)

        self._pool = AsyncConnectionPool(
            self._conninfo,
            min_size=1,
            max_size=4,
            open=False,
            configure=configure,
            kwargs={"autocommit": True},
        )
        await self._pool.open(wait=True, timeout=15)
        t = self.table
        async with self._pool.connection() as conn:
            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {t} (
                    id          uuid PRIMARY KEY,
                    namespace   text NOT NULL DEFAULT 'default',
                    source      text NOT NULL DEFAULT '',
                    doc_hash    text NOT NULL DEFAULT '',
                    chunk_index int  NOT NULL DEFAULT 0,
                    content     text NOT NULL,
                    metadata    jsonb NOT NULL DEFAULT '{{}}'::jsonb,
                    embedding   vector({self.dim}) NOT NULL,
                    created_at  timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            # HNSW: graph index, good recall with no training step, fine for < ~10M rows.
            await conn.execute(
                f"CREATE INDEX IF NOT EXISTS {t}_hnsw ON {t} USING hnsw (embedding vector_cosine_ops)"
            )
            await conn.execute(f"CREATE INDEX IF NOT EXISTS {t}_ns_src ON {t} (namespace, source)")

    async def add(
        self, texts: list[str], metadatas: list[dict[str, Any]] | None = None, namespace: str = "default"
    ) -> list[str]:
        vectors = await self._embed_documents(texts)
        metas = metadatas or [{} for _ in texts]
        ids = [str(uuid.uuid4()) for _ in texts]
        async with self._pool.connection() as conn, conn.transaction():
            await self._insert(conn, namespace, ids, texts, metas, vectors)
        return ids

    async def replace_document(
        self,
        namespace: str,
        source: str,
        doc_hash: str,
        texts: list[str],
        metadatas: list[dict[str, Any]],
    ) -> ReplaceOutcome:
        t = self.table
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT DISTINCT doc_hash FROM {t} WHERE namespace = %s AND source = %s", (namespace, source)
            )
            hashes = {r[0] for r in await cur.fetchall()}
        if hashes == {doc_hash}:
            return "unchanged"
        # Embed before opening the transaction: it is the slow part and needs no lock.
        vectors = await self._embed_documents(texts)
        metas = [{**m, "source": source, "doc_hash": doc_hash} for m in metadatas]
        ids = [str(uuid.uuid4()) for _ in texts]
        async with self._pool.connection() as conn, conn.transaction():
            # Serialise writers of the same document so two concurrent ingests cannot both
            # delete-then-insert and leave double chunks.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{t}:{namespace}:{source}",)
            )
            await conn.execute(f"DELETE FROM {t} WHERE namespace = %s AND source = %s", (namespace, source))
            await self._insert(conn, namespace, ids, texts, metas, vectors)
        return "replaced" if hashes else "inserted"

    async def _insert(
        self,
        conn: Any,
        namespace: str,
        ids: list[str],
        texts: list[str],
        metas: list[dict[str, Any]],
        vectors: list[list[float]],
    ) -> None:
        from pgvector import Vector

        rows = [
            (
                row_id,
                namespace,
                str(meta.get("source", "")),
                str(meta.get("doc_hash", "")),
                int(meta.get("chunk_index", i)),
                text,
                json.dumps(meta),
                Vector(vec),
            )
            for i, (row_id, text, meta, vec) in enumerate(zip(ids, texts, metas, vectors, strict=True))
        ]
        async with conn.cursor() as cur:
            await cur.executemany(
                f"INSERT INTO {self.table} "
                "(id, namespace, source, doc_hash, chunk_index, content, metadata, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)",
                rows,
            )

    async def search(
        self, query: str, k: int = 4, namespace: str = "default", min_score: float | None = None
    ) -> list[MemoryHit]:
        from pgvector import Vector

        q = Vector(await self._embed_query(query))
        async with self._pool.connection() as conn:
            # `<=>` is cosine distance; similarity = 1 - distance.
            cur = await conn.execute(
                f"SELECT id, content, metadata, 1 - (embedding <=> %s) AS score "
                f"FROM {self.table} WHERE namespace = %s ORDER BY embedding <=> %s LIMIT %s",
                (q, namespace, q, k),
            )
            rows = await cur.fetchall()
        hits = [MemoryHit(id=str(r[0]), content=r[1], score=float(r[3]), metadata=r[2] or {}) for r in rows]
        if min_score is not None:
            hits = [h for h in hits if h.score >= min_score]
        return hits

    async def _scalar(self, sql: str, params: tuple[Any, ...]) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(sql, params)
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def count(self, namespace: str = "default") -> int:
        return await self._scalar(f"SELECT count(*) FROM {self.table} WHERE namespace = %s", (namespace,))

    async def count_documents(self, namespace: str = "default") -> int:
        return await self._scalar(
            f"SELECT count(DISTINCT source) FROM {self.table} WHERE namespace = %s", (namespace,)
        )

    async def count_source(self, namespace: str, source: str) -> int:
        return await self._scalar(
            f"SELECT count(*) FROM {self.table} WHERE namespace = %s AND source = %s", (namespace, source)
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


async def build_memory(settings: Settings, backend: EmbeddingBackend) -> SemanticMemory:
    """pgvector when DATABASE_URL is set and reachable, otherwise in-memory with a warning."""
    if settings.database_url:
        store = PgVectorMemory(backend, settings.database_url)
        try:
            await store.connect()
            log.info("semantic memory: pgvector table %s (%s)", store.table, backend.model_id)
            return store
        except Exception as exc:  # noqa: BLE001 - any connection problem means fall back
            log.warning("pgvector unavailable (%s); using in-memory semantic memory", exc)
            await store.close()
    else:
        log.info("semantic memory: in-memory (DATABASE_URL not set)")
    return InMemorySemanticMemory(backend)
