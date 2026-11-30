"""Wire the runtime together: settings -> model, memory, checkpointer, bus -> engine.

Kept separate from server.py so tests can build a fully working engine with in-memory
everything and no gRPC.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from agentmesh_bus import EventBus, InMemoryBus, ReconnectingBus, build_bus
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from .agents.registry import AgentDeps
from .config import Settings
from .llm import build_chat_model, resolve_provider
from .memory import (
    InMemorySemanticMemory,
    KnowledgeService,
    SemanticMemory,
    build_embeddings,
    build_memory,
)
from .memory.seed import seed_knowledge
from .runs.checkpointer import Closer, build_checkpointer
from .runs.engine import RunEngine
from .runs.store import RunStore
from .tools import InMemoryNotesStore, NotesStore, build_notes_store

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Runtime:
    settings: Settings
    engine: RunEngine
    bus: EventBus
    memory: SemanticMemory
    close_checkpointer: Closer
    provider: str
    knowledge: KnowledgeService
    notes: NotesStore

    async def close(self) -> None:
        await self.bus.close()
        await self.memory.close()
        await self.notes.close()
        await self.close_checkpointer()


async def build_runtime(settings: Settings, *, offline: bool = False) -> Runtime:
    """Build everything. `offline=True` forces in-memory bus/memory/checkpointer (tests)."""
    provider = resolve_provider(settings)
    model = build_chat_model(settings, provider)
    backend = build_embeddings(settings)

    memory: SemanticMemory
    checkpointer: BaseCheckpointSaver
    bus: EventBus
    notes: NotesStore
    if offline:
        memory = InMemorySemanticMemory(backend)
        notes = InMemoryNotesStore()
        checkpointer = InMemorySaver()
        bus = InMemoryBus()

        async def close_cp() -> None:
            return None

    else:
        memory = await build_memory(settings, backend)
        notes = await build_notes_store(settings)
        checkpointer, close_cp = await build_checkpointer(settings)
        if settings.bus_url.startswith("memory://"):
            bus = InMemoryBus()
        else:
            # The broker may still be starting (a Docker restart does not honour depends_on), so
            # never settle for in-process events: keep retrying in the background.
            bus = ReconnectingBus(
                lambda: build_bus(settings.bus_url), label=f"bus {_safe_url(settings.bus_url)}"
            )
        await bus.connect()

    knowledge = KnowledgeService(memory, settings)
    inserted = await seed_knowledge(knowledge)
    if inserted:
        log.info("seeded %d knowledge documents", inserted)

    deps = AgentDeps(
        settings=settings, model=model, memory=memory, knowledge=knowledge, notes=notes, provider=provider
    )
    engine = RunEngine(deps, checkpointer, bus, RunStore(settings.run_store_max_events))
    log.info(
        "runtime ready: provider=%s models=%s embeddings=%s demo_mode=%s tools=%s",
        provider,
        deps.models.describe(),
        backend.model_id,
        settings.demo_mode,
        deps.tools.names(),
    )
    return Runtime(settings, engine, bus, memory, close_cp, provider, knowledge, notes)


def _safe_url(url: str) -> str:
    """Drop credentials from a broker URL before it reaches the logs."""
    scheme, _, rest = url.partition("://")
    return f"{scheme}://{rest.split('@')[-1]}"
