"""Embedding providers.

Every provider is returned as an `EmbeddingBackend`: the embedder plus the three facts the
rest of the system needs about it (a stable model id, the vector dimension, and the cosine
similarity below which a hit is noise for *this* model). Scores are not comparable across
models, so the threshold travels with the model instead of being one global number.

- stub: deterministic hashed bag-of-words. No model, no network. Tests and DEMO_MODE.
- fastembed: BAAI/bge-small-en-v1.5 through ONNX Runtime on CPU. Real neural embeddings,
  free, no key, no rate limit. The model (about 70 MB) is downloaded once and cached.
- gemini: gemini-embedding-001 through Google's OpenAI-compatible endpoint (free tier),
  requested at 768 dimensions so pgvector's HNSW index (max 2000) can hold it.
- openai-compatible: any /v1/embeddings endpoint (OpenInfer, Ollama, OpenAI).
- sentence-transformers: local torch model, optional extra (heavy).
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings

from ..config import Settings

log = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

FASTEMBED_DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
GEMINI_DEFAULT_MODEL = "gemini-embedding-001"
GEMINI_DIMENSIONS = 768
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


@dataclass(slots=True)
class EmbeddingBackend:
    embeddings: Embeddings
    dim: int
    # Stable identifier, e.g. "fastembed:BAAI/bge-small-en-v1.5". Vectors from different
    # models must never share an index, so the store derives its table name from this.
    model_id: str
    # Default relevance floor for this model (see docs/evals/retrieval-report.md for how
    # the numbers were measured). KNOWLEDGE_MIN_SCORE overrides it.
    min_score: float


class StubEmbeddings(Embeddings):
    """Hashing-trick embeddings: each token is hashed to one of `dim` buckets."""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in _TOKEN_RE.findall(text.lower()):
            digest = hashlib.blake2b(tok.encode(), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class FastEmbedEmbeddings(Embeddings):
    """Local ONNX embeddings. bge models are asymmetric: queries get a retrieval prefix,
    passages do not, which is what `query_embed` / `passage_embed` take care of."""

    def __init__(self, model_name: str = FASTEMBED_DEFAULT_MODEL) -> None:
        from fastembed import TextEmbedding

        cache_dir = os.environ.get("FASTEMBED_CACHE_PATH") or None
        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


class PacedEmbeddings(Embeddings):
    """Keeps an API embedder under a texts-per-minute quota by waiting, not by failing.

    A sliding one-minute window of send times: before a batch goes out, the wrapper sleeps
    until enough earlier texts have left the window. Embedding runs in a worker thread
    (see SemanticMemory._embed_documents), so the sleep never blocks the event loop.
    """

    def __init__(
        self,
        inner: Embeddings,
        texts_per_minute: int,
        *,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.inner = inner
        self.limit = max(1, texts_per_minute)
        self.window = window_seconds
        self._clock = clock
        self._sleep = sleep
        self._sent: deque[float] = deque()
        self._lock = threading.Lock()

    def _reserve(self, count: int) -> None:
        """Block until `count` more texts fit in the current window, then record them."""
        with self._lock:
            while True:
                now = self._clock()
                while self._sent and now - self._sent[0] >= self.window:
                    self._sent.popleft()
                if len(self._sent) + count <= self.limit:
                    self._sent.extend([now] * count)
                    return
                # Wait until the oldest text that has to leave the window has left it.
                overflow = len(self._sent) + count - self.limit
                self._sleep(max(0.01, self._sent[overflow - 1] + self.window - now))

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.limit):
            batch = texts[start : start + self.limit]
            self._reserve(len(batch))
            vectors.extend(self.inner.embed_documents(batch))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        self._reserve(1)
        return self.inner.embed_query(text)


def stub_backend() -> EmbeddingBackend:
    return EmbeddingBackend(StubEmbeddings(), 128, "stub:hash-128", min_score=0.05)


def build_embeddings(settings: Settings) -> EmbeddingBackend:
    """Build the configured backend. Falls back to the stub if the provider is unusable."""
    provider = "stub" if settings.demo_mode else settings.embeddings_provider
    try:
        return _build(settings, provider)
    except Exception as exc:  # noqa: BLE001 - a broken embedder must not stop the runtime
        log.warning("embeddings provider %r unavailable (%s); using stub embeddings", provider, exc)
        return stub_backend()


def _build(settings: Settings, provider: str) -> EmbeddingBackend:
    if provider == "fastembed":
        model = settings.embeddings_model or FASTEMBED_DEFAULT_MODEL
        emb = FastEmbedEmbeddings(model)
        dim = len(emb.embed_query("dimension probe"))
        return EmbeddingBackend(emb, dim, f"fastembed:{model}", min_score=0.55)

    if provider == "gemini":
        from langchain_openai import OpenAIEmbeddings

        if not settings.gemini_api_key:
            raise ValueError("EMBEDDINGS_PROVIDER=gemini requires GEMINI_API_KEY")
        model = settings.embeddings_model or GEMINI_DEFAULT_MODEL
        emb: Embeddings = OpenAIEmbeddings(
            model=model,
            base_url=GEMINI_BASE_URL,
            api_key=settings.gemini_api_key,
            dimensions=GEMINI_DIMENSIONS,
            check_embedding_ctx_length=False,
            chunk_size=64,
            max_retries=4,
        )
        if settings.embeddings_texts_per_minute > 0:
            emb = PacedEmbeddings(emb, settings.embeddings_texts_per_minute)
        dim = len(emb.embed_query("dimension probe"))
        return EmbeddingBackend(emb, dim, f"gemini:{model}:{dim}", min_score=0.52)

    if provider == "openai-compatible":
        from langchain_openai import OpenAIEmbeddings

        model = settings.embeddings_model or "text-embedding-3-small"
        base = settings.openinfer_base_url or settings.ollama_base_url
        emb = OpenAIEmbeddings(
            model=model,
            base_url=base,
            api_key=settings.openinfer_api_key or "not-needed",
            check_embedding_ctx_length=False,
        )
        # Probe once to learn the dimension; endpoints differ (768, 1024, 1536...).
        dim = len(emb.embed_query("dimension probe"))
        return EmbeddingBackend(emb, dim, f"openai-compatible:{model}", min_score=0.3)

    if provider == "sentence-transformers":
        from sentence_transformers import SentenceTransformer

        class _ST(Embeddings):
            def __init__(self) -> None:
                self.model = SentenceTransformer("all-MiniLM-L6-v2")

            def embed_documents(self, texts: list[str]) -> list[list[float]]:
                return self.model.encode(texts, normalize_embeddings=True).tolist()

            def embed_query(self, text: str) -> list[float]:
                return self.model.encode([text], normalize_embeddings=True)[0].tolist()

        return EmbeddingBackend(_ST(), 384, "sentence-transformers:all-MiniLM-L6-v2", min_score=0.3)

    return stub_backend()
