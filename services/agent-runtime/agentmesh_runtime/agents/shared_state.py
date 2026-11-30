"""Shared, revisioned state for a lead agent and its specialists.

The board is a key/value store inside the graph state, merged by a LangGraph reducer:

    {"rev": 7,
     "entries": {"moment_knm": {"value": {...}, "rev": 3, "author": "direct:t1", "prev_rev": 0}},
     "log": [{"rev": 3, "key": "moment_knm", "author": "direct:t1"}, ...],
     "conflicts": [...]}

* Revisioned: every accepted write bumps a global revision and stamps the entry with it, so
  any value can be traced to the write (and the task) that produced it.
* Compare-and-set: a write carries the revision of the entry it was based on
  (`expected_rev`, 0 for "the key must not exist yet"). If the entry changed in between,
  the write is refused and recorded under `conflicts`, never applied silently. A write with
  `expected_rev=None` is a blind overwrite and is only used by the lead.
* Durable for free: the board is part of the graph state, so every accepted write is in the
  checkpoint written after the node that made it. A node that is replayed after a crash
  produces its writes again, but the reducer only ever sees the writes of the node run that
  completed, so nothing is applied twice.

Readers get a `snapshot` of named keys with their revisions; they never hold a reference to
the board itself.
"""

from __future__ import annotations

from typing import Any

EMPTY: dict[str, Any] = {"rev": 0, "entries": {}, "log": [], "conflicts": []}


def write(key: str, value: Any, *, author: str, expected_rev: int | None) -> dict[str, Any]:
    return {"key": key, "value": value, "author": author, "expected_rev": expected_rev}


def apply_writes(current: dict[str, Any] | None, writes: Any) -> dict[str, Any]:
    """Reducer. `writes` is a list of `write(...)` dicts (or one dict, or a whole board on init)."""
    board = {
        "rev": int((current or EMPTY)["rev"]),
        "entries": dict((current or EMPTY)["entries"]),
        "log": list((current or EMPTY)["log"]),
        "conflicts": list((current or EMPTY)["conflicts"]),
    }
    if not writes:
        return board
    if isinstance(writes, dict) and "entries" in writes:  # a full board (state initialisation)
        return {**EMPTY, **writes}
    for w in [writes] if isinstance(writes, dict) else list(writes):
        key = str(w["key"])
        existing = board["entries"].get(key)
        current_rev = int(existing["rev"]) if existing else 0
        expected = w.get("expected_rev")
        if expected is not None and int(expected) != current_rev:
            board["conflicts"].append(
                {"key": key, "author": w.get("author"), "expected_rev": expected, "actual_rev": current_rev}
            )
            continue
        board["rev"] += 1
        board["entries"][key] = {
            "value": w.get("value"),
            "rev": board["rev"],
            "author": w.get("author", ""),
            "prev_rev": current_rev,
        }
        board["log"].append({"rev": board["rev"], "key": key, "author": w.get("author", "")})
    return board


def snapshot(board: dict[str, Any] | None, keys: list[str] | None = None) -> dict[str, Any]:
    """Read-only copy of the named keys (all keys when None), each with its revision."""
    entries = (board or EMPTY)["entries"]
    names = list(entries) if keys is None else [k for k in keys if k in entries]
    return {
        k: {"value": entries[k]["value"], "rev": entries[k]["rev"], "author": entries[k]["author"]}
        for k in names
    }


def revision_of(board: dict[str, Any] | None, key: str) -> int:
    entry = (board or EMPTY)["entries"].get(key)
    return int(entry["rev"]) if entry else 0
