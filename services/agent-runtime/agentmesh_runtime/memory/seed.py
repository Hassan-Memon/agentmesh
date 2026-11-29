"""Seed documents for the knowledge base.

A RAG demo with an empty index is a sad demo. At startup the runtime ingests these through
the same KnowledgeService as every other document, so seeding is idempotent by content hash
(a restart re-ingests nothing) and the seeds carry the same provenance as real documents.
The full corpus (docs/) is ingested over the HTTP API with `python infra/ingest_docs.py`.
"""

from __future__ import annotations

from .knowledge import KNOWLEDGE_NAMESPACE, KnowledgeService

__all__ = ["KNOWLEDGE_NAMESPACE", "SEED_DOCUMENTS", "seed_knowledge"]

SEED_DOCUMENTS: list[tuple[str, dict[str, str]]] = [
    (
        "AgentMesh runs each LangGraph agent inside a Python runtime that exposes a gRPC AgentService. "
        "The TypeScript gateway calls StartRun and receives a server stream of RunEvent messages.",
        {"title": "Architecture: gRPC between gateway and runtime", "source": "seed://architecture-grpc"},
    ),
    (
        "Every node start, node finish, token usage report, interrupt and completion is published to a "
        "RabbitMQ topic exchange named agentmesh.events with routing key run.<run_id>.<type>. "
        "Kafka or Redpanda can replace RabbitMQ behind the same bus interface.",
        {"title": "Event bus and routing keys", "source": "seed://event-bus"},
    ),
    (
        "Human-in-the-loop approval uses LangGraph interrupt(). The reviewer agent pauses, the gateway "
        "marks the run waiting_approval, and POST /runs/:id/approve resumes the graph from its "
        "Postgres checkpoint with Command(resume=...).",
        {"title": "Human in the loop", "source": "seed://human-in-the-loop"},
    ),
    (
        "Memory strategy: short-term memory is LangGraph state, episodic memory is the checkpoint history "
        "in Postgres, and semantic memory is a pgvector table with an HNSW cosine index. A context "
        "budgeter trims messages by token count before every model call.",
        {"title": "Memory and context strategy", "source": "seed://memory-strategy"},
    ),
    (
        "The dashboard is a Next.js 15 App Router application. Lists are server components that fetch "
        "from the gateway REST API; the run detail page is a client component that joins a Socket.IO "
        "room and renders RunEvents as a live timeline.",
        {"title": "Dashboard", "source": "seed://dashboard"},
    ),
    (
        "LLM access goes through a provider abstraction. With DEMO_MODE=1 a deterministic stub model "
        "answers; otherwise ChatOpenAI with a base_url targets OpenInfer, Ollama, Groq, Gemini or "
        "OpenRouter.",
        {"title": "LLM providers", "source": "seed://llm-providers"},
    ),
]


async def seed_knowledge(knowledge: KnowledgeService) -> int:
    """Ingest the seed documents. Returns how many were new or changed."""
    changed = 0
    for text, meta in SEED_DOCUMENTS:
        result = await knowledge.ingest(meta["title"], text, source=meta["source"])
        changed += result.outcome != "unchanged"
    return changed
