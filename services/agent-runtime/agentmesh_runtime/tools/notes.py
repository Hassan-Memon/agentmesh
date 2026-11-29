"""Notes store: the durable target of the `record_note` tool, and its effect ledger.

This is where "prevent duplicate effects" is actually enforced. Every write carries an
idempotency key (one per run + tool + arguments) and the key is UNIQUE in the table:

    INSERT ... ON CONFLICT (idempotency_key) DO NOTHING

So the effect and the record that it happened are the same row, written atomically. If the
runtime dies after the insert but before the checkpoint, the resumed run calls the tool
again with the same key and gets the existing note back with `created = False`. No second
note, no matter how many retries, replays or restarts.

For a tool whose effect is in another system (an email, a CAD job), the same key would be
passed to that system as its idempotency key; the pattern does not change.
"""

from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ..config import Settings

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Note:
    id: str
    run_id: str
    title: str
    body: str
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "run_id": self.run_id,
            "title": self.title,
            "body": self.body,
            "created_at": self.created_at,
        }


class NotesStore(ABC):
    @abstractmethod
    async def record(self, key: str, run_id: str, title: str, body: str) -> tuple[Note, bool]:
        """Write the note once. Returns (note, created); created is False on a repeat."""

    @abstractmethod
    async def list(self, limit: int = 50) -> list[Note]: ...

    async def close(self) -> None:
        return None


class InMemoryNotesStore(NotesStore):
    def __init__(self) -> None:
        self._by_key: dict[str, Note] = {}

    async def record(self, key: str, run_id: str, title: str, body: str) -> tuple[Note, bool]:
        existing = self._by_key.get(key)
        if existing is not None:
            return existing, False
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        note = Note(str(uuid.uuid4()), run_id, title, body, now)
        self._by_key[key] = note
        return note, True

    async def list(self, limit: int = 50) -> list[Note]:
        return list(reversed(list(self._by_key.values())))[:limit]


class PgNotesStore(NotesStore):
    TABLE = "agent_notes"
    COLUMNS = "id, run_id, title, body, created_at"

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo
        self._pool: Any = None

    async def connect(self) -> None:
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._conninfo, min_size=1, max_size=2, open=False, kwargs={"autocommit": True}
        )
        await self._pool.open(wait=True, timeout=15)
        async with self._pool.connection() as conn:
            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {self.TABLE} (
                    id              uuid PRIMARY KEY,
                    idempotency_key text NOT NULL UNIQUE,
                    run_id          text NOT NULL,
                    title           text NOT NULL,
                    body            text NOT NULL,
                    created_at      timestamptz NOT NULL DEFAULT now()
                )
                """
            )

    async def record(self, key: str, run_id: str, title: str, body: str) -> tuple[Note, bool]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"INSERT INTO {self.TABLE} (id, idempotency_key, run_id, title, body) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING "
                "RETURNING id, run_id, title, body, created_at",
                (str(uuid.uuid4()), key, run_id, title, body),
            )
            row = await cur.fetchone()
            created = row is not None
            if row is None:
                cur = await conn.execute(
                    f"SELECT {self.COLUMNS} FROM {self.TABLE} WHERE idempotency_key = %s",
                    (key,),
                )
                row = await cur.fetchone()
        return _note(row), created

    async def list(self, limit: int = 50) -> list[Note]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT {self.COLUMNS} FROM {self.TABLE} ORDER BY created_at DESC LIMIT %s",
                (limit,),
            )
            rows = await cur.fetchall()
        return [_note(r) for r in rows]

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


def _note(row: Any) -> Note:
    created = row[4].astimezone(UTC).isoformat().replace("+00:00", "Z")
    return Note(str(row[0]), row[1], row[2], row[3], created)


async def build_notes_store(settings: Settings) -> NotesStore:
    """Postgres when DATABASE_URL is set and reachable, otherwise in-memory with a warning."""
    if settings.database_url:
        store = PgNotesStore(settings.database_url)
        try:
            await store.connect()
            log.info("notes store: postgres table %s", store.TABLE)
            return store
        except Exception as exc:  # noqa: BLE001
            log.warning("postgres notes store unavailable (%s); using in-memory notes", exc)
            await store.close()
    return InMemoryNotesStore()
