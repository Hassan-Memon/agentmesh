"""Typed tools: specs, the executor that enforces limits and idempotency, and the built-ins."""

from .base import (
    ToolContext,
    ToolError,
    ToolExecutor,
    ToolRegistry,
    ToolResult,
    ToolSpec,
    TransientToolError,
    idempotency_key,
)
from .builtin import default_registry, knowledge_search, record_note
from .calculator import calculator
from .notes import InMemoryNotesStore, Note, NotesStore, PgNotesStore, build_notes_store

__all__ = [
    "InMemoryNotesStore",
    "Note",
    "NotesStore",
    "PgNotesStore",
    "ToolContext",
    "ToolError",
    "ToolExecutor",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "TransientToolError",
    "build_notes_store",
    "calculator",
    "default_registry",
    "idempotency_key",
    "knowledge_search",
    "record_note",
]
