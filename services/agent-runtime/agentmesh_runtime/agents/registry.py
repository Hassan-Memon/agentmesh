"""Agent registry: the single place that knows which graphs exist.

An agent is a function `build_graph(deps) -> StateGraph` plus metadata. The run engine
compiles the graph with a checkpointer at startup. Adding an agent is one import and one
entry in REGISTRY; the gateway and dashboard discover it through ListAgents.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langchain_core.language_models.chat_models import BaseChatModel

from ..config import Settings

if TYPE_CHECKING:
    from langgraph.graph import StateGraph

    from ..memory.knowledge import KnowledgeService
    from ..memory.store import SemanticMemory
    from ..models.gateway import ModelGateway
    from ..tools.base import ToolExecutor, ToolRegistry
    from ..tools.notes import NotesStore
    from .workflows import WorkflowLibrary


@dataclass(slots=True)
class AgentDeps:
    """Runtime dependencies injected into every graph builder."""

    settings: Settings
    model: BaseChatModel
    memory: SemanticMemory
    # Everything below is derived from the three fields above when not given, so a test can
    # still build deps from (settings, model, memory) alone.
    knowledge: KnowledgeService = None  # type: ignore[assignment]
    notes: NotesStore = None  # type: ignore[assignment]
    tools: ToolRegistry = None  # type: ignore[assignment]
    executor: ToolExecutor = None  # type: ignore[assignment]
    # Logical model roles for multi-agent graphs (lead, specialist). `provider` is the provider
    # of `model`, so a role with no configuration of its own can fall back to it.
    models: ModelGateway = None  # type: ignore[assignment]
    # Reviewed workflow scripts the lead agent may use instead of planning with a model.
    workflows: WorkflowLibrary = None  # type: ignore[assignment]
    provider: str = ""

    def __post_init__(self) -> None:
        from ..llm import StubChatModel
        from ..memory.knowledge import KnowledgeService
        from ..models.gateway import ModelGateway
        from ..tools import InMemoryNotesStore, ToolExecutor, default_registry

        if self.knowledge is None:
            self.knowledge = KnowledgeService(self.memory, self.settings)
        if self.notes is None:
            self.notes = InMemoryNotesStore()
        if self.tools is None:
            self.tools = default_registry()
        if self.executor is None:
            self.executor = ToolExecutor(self.tools, timeout_seconds=self.settings.tool_timeout_seconds)
        if self.workflows is None:
            from .workflows import BUILTIN_DIR, WorkflowLibrary

            self.workflows = WorkflowLibrary.load(BUILTIN_DIR, self.settings.workflows_dir)
        if self.models is None:
            provider = "stub" if isinstance(self.model, StubChatModel) else self.provider
            self.models = ModelGateway(self.settings, self.model, provider or self.settings.llm_provider)


@dataclass(slots=True)
class AgentSpec:
    name: str
    description: str
    version: str
    build_graph: Callable[[AgentDeps], StateGraph]
    capabilities: list[str] = field(default_factory=list)
    requires_approval: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "capabilities": list(self.capabilities),
            "requires_approval": self.requires_approval,
        }


def _build_registry() -> dict[str, AgentSpec]:
    # Imported lazily to avoid an import cycle (agents import AgentDeps from here).
    from . import engineer, lead, researcher, reviewer, writer

    specs = [
        AgentSpec(
            name="researcher",
            description=(
                "Answers questions with retrieval-augmented generation over the pgvector knowledge base."
            ),
            version="0.1.0",
            build_graph=researcher.build_graph,
            capabilities=["rag", "pgvector", "citations"],
        ),
        AgentSpec(
            name="writer",
            description="Produces an outline and then a full draft for a requested piece of writing.",
            version="0.1.0",
            build_graph=writer.build_graph,
            capabilities=["writing", "two-step"],
        ),
        AgentSpec(
            name="reviewer",
            description=(
                "Reviews submitted text, then pauses for a human approve/reject decision before finalizing."
            ),
            version="0.1.0",
            build_graph=reviewer.build_graph,
            capabilities=["review", "hitl", "interrupt"],
            requires_approval=True,
        ),
        AgentSpec(
            name="engineer",
            description=(
                "Tool-using agent: searches the knowledge base, calculates exactly, and records notes. "
                "Writes pause for human approval and are applied exactly once."
            ),
            version="0.1.0",
            build_graph=engineer.build_graph,
            capabilities=["tools", "rag", "calculator", "hitl", "idempotent-effects"],
        ),
        AgentSpec(
            name="lead",
            description=(
                "Lead agent: plans an engineering task, delegates each step to a specialist with a "
                "private context (formulas go straight to the calculator), shares results on a "
                "revisioned board, verifies them independently and writes the report."
            ),
            version="0.1.0",
            build_graph=lead.build_graph,
            capabilities=["multi-agent", "delegation", "shared-state", "model-roles", "verification"],
        ),
    ]
    return {s.name: s for s in specs}


REGISTRY: dict[str, AgentSpec] = _build_registry()


def list_agents() -> list[AgentSpec]:
    return list(REGISTRY.values())


def get_agent(name: str) -> AgentSpec:
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown agent {name!r}; known: {sorted(REGISTRY)}") from None
