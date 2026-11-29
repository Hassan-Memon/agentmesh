"""The built-in tools: knowledge_search and record_note (calculator lives in calculator.py).

Each one exists because of a failure that shows up in real agent deployments:

* knowledge_search  Answers that are not grounded in anything. Every hit comes back with its
                    source, heading and similarity score, and hits under the relevance floor
                    are dropped, so "nothing relevant was found" is a result the model can see.
* calculator        Models doing arithmetic in prose. A deterministic operation needs no
                    inference and its result can be re-checked.
* record_note       Side effects that repeat when a run is retried or resumed. The write needs
                    human approval and is keyed by an idempotency key (see notes.py).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..memory.knowledge import LimitExceeded
from .base import ToolContext, ToolError, ToolRegistry, ToolSpec
from .calculator import calculator

MAX_NOTE_TITLE_CHARS = 120
MAX_NOTE_BODY_CHARS = 2000
RESULT_CONTENT_CHARS = 700


class KnowledgeSearchArgs(BaseModel):
    query: str = Field(description="What to look up, as a short natural-language question.", min_length=1)
    k: int = Field(default=4, ge=1, le=10, description="How many passages to return (1-10).")


async def _knowledge_search(args: KnowledgeSearchArgs, ctx: ToolContext) -> dict[str, Any]:
    try:
        hits = await ctx.knowledge.search(args.query, k=args.k)
    except LimitExceeded as exc:
        raise ToolError(str(exc)) from None
    results = [
        {
            "title": h.metadata.get("title", "untitled"),
            "source": h.metadata.get("source", ""),
            "heading": h.metadata.get("heading", ""),
            "score": round(h.score, 4),
            "content": h.content[:RESULT_CONTENT_CHARS],
        }
        for h in hits
    ]
    out: dict[str, Any] = {"query": args.query, "count": len(results), "results": results}
    if not results:
        out["note"] = (
            f"No passage scored above the relevance floor ({ctx.knowledge.min_score:.2f}). "
            "The knowledge base does not cover this; say so instead of guessing."
        )
    return out


knowledge_search = ToolSpec(
    name="knowledge_search",
    description=(
        "Search the project knowledge base. Returns passages with title, source and a similarity "
        "score. Cite the titles you use in square brackets. Read-only."
    ),
    args_model=KnowledgeSearchArgs,
    handler=_knowledge_search,
    retries=2,
)


class RecordNoteArgs(BaseModel):
    title: str = Field(description="Short title for the note.", min_length=1, max_length=MAX_NOTE_TITLE_CHARS)
    body: str = Field(
        description="The note itself: the decision, result or fact to keep, in plain text.",
        min_length=1,
        max_length=MAX_NOTE_BODY_CHARS,
    )


async def _record_note(args: RecordNoteArgs, ctx: ToolContext) -> dict[str, Any]:
    note, created = await ctx.notes.record(ctx.idempotency_key, ctx.run_id, args.title, args.body)
    # Make the note part of shared memory so later runs can retrieve it. Ingestion is
    # idempotent by content hash, so a repeated call re-indexes nothing either.
    indexed = True
    try:
        await ctx.knowledge.ingest(args.title, args.body, source=f"note://{note.id}")
    except ValueError:
        indexed = False
    return {
        "note_id": note.id,
        "title": note.title,
        "created": created,
        "deduplicated": not created,
        "indexed": indexed,
        "source": f"note://{note.id}",
    }


record_note = ToolSpec(
    name="record_note",
    description=(
        "Save a note to the project's shared memory so future runs can find it. This writes data: "
        "use it only when the user asks to record, save or note something. A human approves the "
        "call before it runs."
    ),
    args_model=RecordNoteArgs,
    handler=_record_note,
    side_effect=True,
    requires_approval=True,
)


def default_registry() -> ToolRegistry:
    return ToolRegistry([knowledge_search, calculator, record_note])
