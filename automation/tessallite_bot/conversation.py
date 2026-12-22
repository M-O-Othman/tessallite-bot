"""The one persistent conversation per project (spec section 3.2).

Entries are what the owner said, what the Chief of Staff said, and what happened:

* ``owner``     a message typed by the owner
* ``chief``     a Chief of Staff reply (markdown)
* ``event``     a one-line event chip written by the narrator from a recorded event
* ``decision``  a question for the owner with buttons; resolved once
* ``briefing``  a Chief of Staff summary posted without a question

Identifiers never go into ``text``; they go into ``details`` and are shown behind a
Details expander.  Entries are append-only except a decision's resolution.

Archiving (owner, 20 Nov 2026: "Hide, Elkabeer forgets") hides a view's entries up to a point:
``entries`` no longer returns them, so neither the page nor the Chief of Staff's recent
conversation sees them, except decisions still waiting for an answer.  Nothing is deleted;
``restore`` shows them again.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from . import qa_ledger

__all__ = ["CONVERSATION_SCHEMA", "KINDS", "append", "archive", "archived_upto", "entries", "get", "resolve",
           "restore", "state_get", "state_set"]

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
CREATE INDEX IF NOT EXISTS conversation_unanswered ON conversation_entries(project,id)
 WHERE kind = 'decision' AND decision_json IS NOT NULL AND json_extract(decision_json, '$.resolved') IS NULL;
CREATE TABLE IF NOT EXISTS conversation_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
""" + qa_ledger.QA_SCHEMA   # every card is in the question ledger

KINDS = ("owner", "chief", "event", "decision")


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
    entry_id = int(cursor.lastrowid)
    if kind == "decision":
        qa_ledger.card_posted(db, project, entry_id, text, decision or {})
        _supersede(db, project, entry_id, decision or {})
    return entry_id


def _subjects(decision: dict[str, Any]) -> set[tuple[Any, ...]]:
    """What a card decides: (action type, branch, run, routine) of each option that acts on a
    branch, a run or a routine.  Two open cards with a subject in common ask the same thing."""
    found = set()
    for option in decision.get("options") or []:
        action = option.get("action") or {}
        # names and ids only (a routine design carries the whole definition under "routine")
        keys = tuple(v if isinstance(v, (str, int)) else None
                     for v in (action.get("branch"), action.get("run_id"), action.get("routine")))
        if isinstance(action.get("type"), str) and any(k is not None for k in keys):
            found.add((action["type"], *keys))
    return found


def _supersede(db: sqlite3.Connection, project: str | None, entry_id: int, decision: dict[str, Any]) -> None:
    """A question asked again closes its earlier, unanswered cards (owner, 22 Nov 2026: cards
    answered through a newer copy stayed open and kept counting as waiting for the owner)."""
    subjects = _subjects(decision)
    if not subjects:
        return
    view, params = _view_where(project)
    for row in db.execute(f"SELECT id, decision_json FROM conversation_entries WHERE id < ? AND {view} "
                          f"AND {_OPEN_DECISION}", (entry_id, *params)).fetchall():
        earlier = json.loads(row[1] or "{}")
        if _subjects(earlier) & subjects:
            earlier["resolved"] = {"choice": None, "superseded_by": entry_id, "utc": _utc(),
                                   "note": "Asked again below; answer the newer question"}
            db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
                       (json.dumps(earlier, sort_keys=True, default=str), row[0]))
            qa_ledger.card_closed(db, row[0], earlier["resolved"]["note"], superseded_by=entry_id)


def withdraw_outdated(db: sqlite3.Connection, machines: dict[str, bool]) -> list[int]:
    """Close the open cards asked while named machines were on or off, once one of them has been
    switched (owner, 10 Dec 2026: a card asked to switch the fixers back on after a settings change
    had switched them on, and its later answer "keep them off" stood as a decision).  A machine no
    longer configured counts as off.  Returns the closed card ids; the caller commits."""
    closed = []
    for entry_id, raw in db.execute(f"SELECT id, decision_json FROM conversation_entries WHERE {_OPEN_DECISION}"
                                    " AND json_extract(decision_json, '$.machines') IS NOT NULL").fetchall():
        decision = json.loads(raw or "{}")
        asked = decision.get("machines") or {}
        changed = sorted(name for name, on in asked.items() if machines.get(name, False) != bool(on))
        if not changed:
            continue
        now = ", ".join(f"{name} is {'on' if machines.get(name, False) else 'off'}" for name in changed)
        note = f"Withdrawn: the machines changed since this was asked ({now})"[:200]
        decision["resolved"] = {"choice": None, "utc": _utc(), "note": note, "withdrawn": True}
        db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
                   (json.dumps(decision, sort_keys=True, default=str), entry_id))
        qa_ledger.card_withdrawn(db, entry_id, note)
        closed.append(entry_id)
    return closed


def _row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["details"] = json.loads(item.pop("details_json") or "{}")
    item["cards"] = json.loads(item.pop("cards_json") or "[]")
    raw = item.pop("decision_json")
    item["decision"] = json.loads(raw) if raw else None
    return item


def _view_where(project: str | None) -> tuple[str, list[Any]]:
    """The entries one view shows: a project's own plus those of no project; all for None."""
    return ("(project = ? OR project IS NULL)", [project]) if project else ("1 = 1", [])


def _archive_key(project: str | None) -> str:
    return f"chat_archived:{project or '*'}"


# a question still waiting for the owner's answer is never archived
_OPEN_DECISION = ("(kind = 'decision' AND decision_json IS NOT NULL"
                  " AND json_extract(decision_json, '$.resolved') IS NULL)")


def open_run_cards(db: sqlite3.Connection, project: str | None = None) -> dict[int, int]:
    """Map runs to their newest answerable card, including archived conversations."""
    view, params = _view_where(project)
    cards = {}
    for row in db.execute(f"SELECT id, decision_json FROM conversation_entries WHERE {_OPEN_DECISION} "
                          f"AND {view} ORDER BY project, id", params):
        for option in json.loads(row["decision_json"]).get("options") or []:
            run_id = (option.get("action") or {}).get("run_id")
            if isinstance(run_id, int):
                cards[run_id] = max(cards.get(run_id, 0), row["id"])
    return cards


def newest_run_card(db: sqlite3.Connection, run_id: int, action_types: set[str]) -> dict[str, Any] | None:
    """The newest card, answered or not, with an option of one of ``action_types`` for this run."""
    for row in db.execute("SELECT * FROM conversation_entries WHERE kind = 'decision' AND decision_json IS NOT NULL "
                          "AND json_extract(details_json, '$.run_id') = ? ORDER BY id DESC", (run_id,)):
        entry = _row(row)
        if any((o.get("action") or {}).get("type") in action_types
               and (o.get("action") or {}).get("run_id") == run_id
               for o in (entry["decision"] or {}).get("options") or []):
            return entry
    return None


def archived_upto(db: sqlite3.Connection, project: str | None) -> int:
    """The highest entry id archived in this view (0: nothing archived)."""
    return int(state_get(db, _archive_key(project)) or 0)


def entries(db: sqlite3.Connection, project: str | None, after: int = 0,
            limit: int = 200, *, archived: bool = False) -> list[dict[str, Any]]:
    """Entries newer than ``after``, oldest first.

    A project view shows that project's entries plus entries that belong to no
    project (machine events, global briefings).  ``project=None`` shows everything.
    The first load (``after == 0``) returns the newest ``limit`` entries.  Archived entries
    are left out, except decisions still waiting for an answer; ``archived=True`` returns
    only the archived ones.
    """
    limit = max(1, min(int(limit), 500))
    view, params = _view_where(project)
    where = f"WHERE id > ? AND {view}"
    params = [after, *params]
    upto = archived_upto(db, project)
    if archived:
        where += f" AND id <= ? AND NOT {_OPEN_DECISION}"
        params.append(upto)
    elif upto:
        where += f" AND (id > ? OR {_OPEN_DECISION})"
        params.append(upto)
    order = "ASC" if after else "DESC"
    rows = db.execute(
        f"SELECT * FROM conversation_entries {where} ORDER BY id {order} LIMIT ?", (*params, limit)
    ).fetchall()
    items = [_row(r) for r in rows]
    if after:
        return items
    items.reverse()
    if not archived and len(items) == limit:
        # a question still waiting for an answer stays in view however much was written after it
        # (owner, 26 Nov 2026: the L61 and L119 cards were older than the newest 200 entries, so
        # neither the chat nor the attention list showed them)
        view, view_params = _view_where(project)
        older = db.execute(f"SELECT * FROM conversation_entries WHERE id < ? AND {view} AND {_OPEN_DECISION} "
                           "ORDER BY id", (items[0]["id"], *view_params)).fetchall()
        items = [_row(r) for r in older] + items
    return items


def archive(db: sqlite3.Connection, project: str | None, before_utc: str | None = None) -> int:
    """Archive this view's entries written before ``before_utc`` (all entries when None);
    returns how many are archived now.  The caller commits."""
    view, params = _view_where(project)
    sql = f"SELECT MAX(id) FROM conversation_entries WHERE {view}"
    if before_utc:
        sql += " AND utc < ?"
        params = [*params, before_utc]
    upto = max(int(db.execute(sql, params).fetchone()[0] or 0), archived_upto(db, project))
    if upto:
        state_set(db, _archive_key(project), str(upto))
    return _hidden(db, project, upto)


def _hidden(db: sqlite3.Connection, project: str | None, upto: int) -> int:
    view, params = _view_where(project)
    return int(db.execute(f"SELECT COUNT(*) FROM conversation_entries WHERE id <= ? AND {view} "
                          f"AND NOT {_OPEN_DECISION}", (upto, *params)).fetchone()[0])


def restore(db: sqlite3.Connection, project: str | None) -> int:
    """Show this view's archived entries again; returns how many were hidden."""
    count = _hidden(db, project, archived_upto(db, project))
    state_set(db, _archive_key(project), None)
    return count


def get(db: sqlite3.Connection, entry_id: int) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM conversation_entries WHERE id = ?", (entry_id,)).fetchone()
    return _row(row) if row else None


def resolve(db: sqlite3.Connection, entry_id: int, choice: str, by: str = qa_ledger.OWNER) -> dict[str, Any]:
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
    if option.get("keeps_open"):
        # the press asks for the owner's words (a merge's "Send back": the change to make): the
        # card stays answerable until they come (21 Dec 2026: M27-14's card closed on the press,
        # the change never came, and the lane waited with nothing to answer)
        return option
    decision["resolved"] = {"choice": choice, "utc": _utc()}
    db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
               (json.dumps(decision, sort_keys=True, default=str), entry_id))
    qa_ledger.card_resolved(db, entry_id, option, by)
    return option


def close(db: sqlite3.Connection, entry_id: int, note: str, superseded_by: int | None = None) -> bool:
    """Close an open card answered in the owner's own words (a reply, not one of its buttons);
    False when it is not an open card.  The caller commits."""
    entry = get(db, entry_id)
    decision = (entry or {}).get("decision") or {}
    if not entry or entry["kind"] != "decision" or decision.get("resolved"):
        return False
    decision["resolved"] = {"choice": None, "utc": _utc(), "note": note[:200],
                            **({"superseded_by": superseded_by} if superseded_by else {})}
    db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
               (json.dumps(decision, sort_keys=True, default=str), entry_id))
    qa_ledger.card_closed(db, entry_id, note, superseded_by)
    return True


def answer_run(db: sqlite3.Connection, run_id: int, by: str, text: str) -> bool:
    """A routine run's open question answered in words (the owner's words passed on by the Chief
    of Staff): the ledger records them and the question's card closes, so it no longer waits for
    the owner (24 Nov 2026: the L26 card answered in words on 23 Nov still showed as open).
    False when no question of the run was open.  The caller commits."""
    answered = qa_ledger.answer_run(db, run_id, by, text)
    if answered is None:
        return False
    if answered[1] is not None:
        close(db, answered[1], text)   # its ledger row is answered already, so it keeps these words
    return True


def state_get(db: sqlite3.Connection, key: str) -> str | None:
    row = db.execute("SELECT value FROM conversation_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def state_set(db: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        db.execute("DELETE FROM conversation_state WHERE key = ?", (key,))
    else:
        db.execute("INSERT INTO conversation_state (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
