"""Semantic memory: embeddings, chunking, a vector store and the knowledge service on top."""

from .embeddings import EmbeddingBackend, StubEmbeddings, build_embeddings, stub_backend
from .knowledge import KNOWLEDGE_NAMESPACE, IngestResult, KnowledgeService, LimitExceeded
from .store import InMemorySemanticMemory, MemoryHit, PgVectorMemory, SemanticMemory, build_memory

__all__ = [
    "KNOWLEDGE_NAMESPACE",
    "EmbeddingBackend",
    "InMemorySemanticMemory",
    "IngestResult",
    "KnowledgeService",
    "LimitExceeded",
    "MemoryHit",
    "PgVectorMemory",
    "SemanticMemory",
    "StubEmbeddings",
    "build_embeddings",
    "build_memory",
    "stub_backend",
]
