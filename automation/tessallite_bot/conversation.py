"""The one persistent conversation per project (spec section 3.2).

Entries are what the owner said, what the Chief of Staff said, and what happened:

* ``owner``     a message typed by the owner
* ``chief``     a Chief of Staff reply (markdown)
* ``event``     a one-line event chip written by the narrator from a recorded event
* ``decision``  a question for the owner with buttons; resolved once
* ``briefing``  a Chief of Staff summary posted without a question

Identifiers never go into ``text``; they go into ``details`` and are shown behind a
Details expander.  Entries are append-only except a decision's resolution.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

__all__ = ["CONVERSATION_SCHEMA", "KINDS", "append", "entries", "get", "resolve",
           "state_get", "state_set"]

CONVERSATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversation_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  utc TEXT NOT NULL,
  project TEXT,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  cards_json TEXT NOT NULL DEFAULT '[]',
  decision_json TEXT,
  source_event INTEGER
);
CREATE INDEX IF NOT EXISTS conversation_project ON conversation_entries (project, id);
CREATE TABLE IF NOT EXISTS conversation_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

KINDS = ("owner", "chief", "event", "decision", "briefing")


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def append(db: sqlite3.Connection, project: str | None, kind: str, text: str, *,
           details: dict[str, Any] | None = None, cards: list[dict[str, Any]] | None = None,
           decision: dict[str, Any] | None = None, source_event: int | None = None) -> int:
    """Add one entry; returns its id.  The caller commits."""
    if kind not in KINDS:
        raise ValueError(f"unknown conversation entry kind {kind!r}")
    if kind == "decision" and not (decision and decision.get("options")):
        raise ValueError("a decision entry needs options")
    cursor = db.execute(
        "INSERT INTO conversation_entries (utc, project, kind, text, details_json, cards_json, "
        "decision_json, source_event) VALUES (?,?,?,?,?,?,?,?)",
        (_utc(), project or None, kind, text.strip(),
         json.dumps(details or {}, sort_keys=True, default=str),
         json.dumps(cards or [], default=str),
         json.dumps({**decision, "resolved": None}, sort_keys=True, default=str) if decision else None,
         source_event),
    )
    return int(cursor.lastrowid)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["details"] = json.loads(item.pop("details_json") or "{}")
    item["cards"] = json.loads(item.pop("cards_json") or "[]")
    raw = item.pop("decision_json")
    item["decision"] = json.loads(raw) if raw else None
    return item


def entries(db: sqlite3.Connection, project: str | None, after: int = 0,
            limit: int = 200) -> list[dict[str, Any]]:
    """Entries newer than ``after``, oldest first.

    A project view shows that project's entries plus entries that belong to no
    project (machine events, global briefings).  ``project=None`` shows everything.
    The first load (``after == 0``) returns the newest ``limit`` entries.
    """
    limit = max(1, min(int(limit), 500))
    where, params = ("WHERE id > ?", [after])
    if project:
        where += " AND (project = ? OR project IS NULL)"
        params.append(project)
    order = "ASC" if after else "DESC"
    rows = db.execute(
        f"SELECT * FROM conversation_entries {where} ORDER BY id {order} LIMIT ?", (*params, limit)
    ).fetchall()
    items = [_row(r) for r in rows]
    return items if after else list(reversed(items))


def get(db: sqlite3.Connection, entry_id: int) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM conversation_entries WHERE id = ?", (entry_id,)).fetchone()
    return _row(row) if row else None


def resolve(db: sqlite3.Connection, entry_id: int, choice: str) -> dict[str, Any]:
    """Mark a decision answered with one of its option ids; refuses a second answer."""
    entry = get(db, entry_id)
    if entry is None or entry["kind"] != "decision":
        raise ValueError("no such decision")
    decision = entry["decision"] or {}
    if decision.get("resolved"):
        raise ValueError("this decision was already answered")
    option = next((o for o in decision.get("options", []) if o.get("id") == choice), None)
    if option is None:
        raise ValueError(f"unknown choice {choice!r}")
    decision["resolved"] = {"choice": choice, "utc": _utc()}
    db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
               (json.dumps(decision, sort_keys=True, default=str), entry_id))
    return option


def state_get(db: sqlite3.Connection, key: str) -> str | None:
    row = db.execute("SELECT value FROM conversation_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def state_set(db: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        db.execute("DELETE FROM conversation_state WHERE key = ?", (key,))
    else:
        db.execute("INSERT INTO conversation_state (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
