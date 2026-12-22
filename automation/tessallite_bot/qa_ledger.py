"""The question ledger (owner, 22 Nov 2026): every question a Bot or the Chief of Staff raised and
how it was answered, by the Chief of Staff or the owner, with the option the owner chose.

"I want the loop to keep a ledger of questions and answers raised from bots or chief of staff and
answered by chief of staff or owner, including owner selection of option."  Rows are written where
questions happen: a Bot's question in the loop (loop_driver), every decision card
(conversation.append, resolve, close and the superseding of a card), and the owner's answers given
in words through the Chief of Staff (loop_questions, merge_owner).  Only ``backfill`` reads older
records, once, for the questions asked before the ledger existed.

Who asked and who answered are stored as ids ("chief", "owner" or a Bot's operator id); the
reader turns them into names.  The caller commits.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

__all__ = ["QA_SCHEMA", "CHIEF", "OWNER", "keep_end", "ask", "answer", "answer_run", "chief_answers_in_a_row", "note", "card_posted", "work_of", "digest", "project_decisions", "card_resolved",
           "card_closed", "card_withdrawn", "card_thread", "rows", "daily_answers", "backfill"]

CHIEF, OWNER = "chief", "owner"
OPEN, ANSWERED, REPLACED, WITHDRAWN = "open", "answered", "replaced", "withdrawn"

QA_SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT,
    branch TEXT,
    run_id INTEGER,
    asked_utc TEXT NOT NULL,
    asked_by TEXT NOT NULL,
    question TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    entry_id INTEGER UNIQUE,
    state TEXT NOT NULL DEFAULT 'open',
    answered_utc TEXT,
    answered_by TEXT,
    answer TEXT,
    choice TEXT,
    thread_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS qa_ledger_asked ON qa_ledger(asked_utc);
CREATE INDEX IF NOT EXISTS qa_ledger_answers ON qa_ledger(state,answered_utc,project,answered_by);
"""

MAX_TEXT = 8000


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def ask(db: sqlite3.Connection, project: str | None, branch: str | None, run_id: int | None,
        asked_by: str, question: str, *, options: list[str] | None = None, utc: str | None = None) -> int:
    """Record a question; returns its ledger id."""
    cursor = db.execute(
        "INSERT INTO qa_ledger (project, branch, run_id, asked_utc, asked_by, question, options_json) "
        "VALUES (?,?,?,?,?,?,?)",
        (project or None, branch or None, run_id, utc or _utc(), asked_by or CHIEF,
         (question or "").strip()[:MAX_TEXT], json.dumps(list(options or []))))
    return int(cursor.lastrowid)


def answer(db: sqlite3.Connection, ledger_id: int, by: str, text: str, *, choice: str | None = None,
           state: str = ANSWERED, utc: str | None = None) -> bool:
    """Record the answer of a question still open; False when it was answered already."""
    cursor = db.execute(
        "UPDATE qa_ledger SET state = ?, answered_utc = ?, answered_by = ?, answer = ?, choice = ? "
        "WHERE id = ? AND state = ?",
        (state, utc or _utc(), by, (text or "").strip()[:MAX_TEXT], choice, ledger_id, OPEN))
    return cursor.rowcount > 0


def answer_run(db: sqlite3.Connection, run_id: int, by: str, text: str) -> tuple[int, int | None] | None:
    """The answer to a routine run's newest open question, given in words rather than with one of
    its card's buttons (the owner's words passed on by the Chief of Staff): the answered row's id
    and its card's entry id, or None when no question of the run was open.  Callers go through
    ``conversation.answer_run``, which also closes the card."""
    row = db.execute("SELECT id, entry_id FROM qa_ledger WHERE run_id = ? AND state = ? ORDER BY id DESC LIMIT 1",
                     (run_id, OPEN)).fetchone()
    return (row[0], row[1]) if row and answer(db, row[0], by, text) else None


def chief_answers_in_a_row(db: sqlite3.Connection, run_id: int) -> int:
    """How many of a run's latest questions the Chief of Staff answered since the owner last did."""
    count = 0
    for row in db.execute("SELECT answered_by FROM qa_ledger WHERE run_id = ? AND state = ? "
                          "ORDER BY answered_utc DESC, id DESC", (run_id, ANSWERED)):
        if row[0] != CHIEF:
            break
        count += 1
    return count


def note(db: sqlite3.Connection, ledger_id: int, by: str, text: str) -> None:
    """A follow-up on a question: the owner's words typed on its card, the Chief of Staff's reply,
    or why the Chief of Staff sent a Bot's question to the owner."""
    row = db.execute("SELECT thread_json FROM qa_ledger WHERE id = ?", (ledger_id,)).fetchone()
    if row is None:
        return
    thread = json.loads(row[0] or "[]")
    thread.append({"by": by, "text": (text or "").strip()[:MAX_TEXT], "utc": _utc()})
    db.execute("UPDATE qa_ledger SET thread_json = ? WHERE id = ?", (json.dumps(thread), ledger_id))


def _by_card(db: sqlite3.Connection, entry_id: int) -> int | None:
    row = db.execute("SELECT id FROM qa_ledger WHERE entry_id = ?", (entry_id,)).fetchone()
    return row[0] if row else None


def _about(decision: dict[str, Any]) -> tuple[str | None, int | None]:
    """The branch and run a card's options act on, when they name one."""
    for option in decision.get("options") or []:
        action = option.get("action") or {}
        branch, run_id = action.get("branch"), action.get("run_id")
        if isinstance(branch, str) or isinstance(run_id, int):
            return (branch if isinstance(branch, str) else None), (run_id if isinstance(run_id, int) else None)
    return None, None


# a branch named in a card's words: "lane/L43-password-guessing-limits", or a card that starts
# with its branch ("**integration-work: Should ...")
NAMED_BRANCH = re.compile(r"\b((?:lane|bug|fix|feature)/[A-Za-z0-9._/-]*[A-Za-z0-9])")
LEADING_BRANCH = re.compile(r"^[*\s]*([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*):\s")


def work_of(db: sqlite3.Connection, text: str, decision: dict[str, Any]) -> tuple[str | None, int | None]:
    """The work a card is about (owner, 22 Nov 2026: "add the name of work"): the branch its
    buttons act on, the branch of the routine run they act on, the work the Chief named when it
    asked ("work"), or a branch its text or its buttons' words name."""
    branch, run_id = _about(decision)
    if run_id is not None and branch is None:
        try:
            row = db.execute("SELECT subject FROM scenario_runs WHERE id = ?", (run_id,)).fetchone()
        except sqlite3.OperationalError:   # a store without routine runs
            row = None
        branch = row[0] if row else None
    if branch is None and isinstance(decision.get("work"), str) and decision["work"].strip():
        branch = decision["work"].strip()[:120]
    if branch is None:
        words = [text or ""] + [_option_words(o) for o in decision.get("options") or []]
        named = list(dict.fromkeys(NAMED_BRANCH.findall("\n".join(words))))
        lead = LEADING_BRANCH.match(text or "")
        if len(named) > 1:   # a card about many branches (a queue of changes) is about all of them
            branch = f"{len(named)} tasks"
        else:
            branch = named[0] if named else (lead.group(1) if lead and "-" in lead.group(1) else None)
    return branch, run_id

def card_posted(db: sqlite3.Connection, project: str | None, entry_id: int, text: str,
                decision: dict[str, Any]) -> None:
    """A decision card: it carries a Bot's question already in the ledger ("ledger" in the
    decision), or it is the Chief of Staff's own question."""
    labels = [str(o.get("label") or "") for o in decision.get("options") or []]
    branch, run_id = work_of(db, text, decision)
    linked = decision.get("ledger")
    if isinstance(linked, int):
        link_card(db, linked, entry_id, text, labels)
        return
    lid = ask(db, project, branch, run_id, CHIEF, text, options=labels)
    db.execute("UPDATE qa_ledger SET entry_id = ? WHERE id = ?", (entry_id, lid))


def link_card(db: sqlite3.Connection, ledger_id: int, entry_id: int, text: str, labels: list[str]) -> None:
    """A Bot's question sent to the owner: the entry shows the card the owner was asked, and the
    Bot's own message becomes the first follow-up, before the Chief's reason for sending it on."""
    row = db.execute("SELECT asked_by, asked_utc, question, thread_json FROM qa_ledger WHERE id = ?",
                     (ledger_id,)).fetchone()
    if row is None:
        return
    asker, asked, message, thread = tuple(row)
    thread = [{"by": asker, "text": message, "utc": asked}] + json.loads(thread or "[]")
    db.execute("UPDATE qa_ledger SET entry_id = ?, options_json = ?, question = ?, thread_json = ? WHERE id = ?",
               (entry_id, json.dumps(labels), (text or "").strip()[:MAX_TEXT], json.dumps(thread), ledger_id))


def _option_words(option: dict[str, Any]) -> str:
    action = option.get("action") or {}
    for key in ("answer", "text", "guidance", "change", "instruction"):
        if isinstance(action.get(key), str) and action[key].strip():
            return action[key]
    return str(option.get("label") or "")


def card_resolved(db: sqlite3.Connection, entry_id: int, option: dict[str, Any], by: str = OWNER) -> None:
    """The owner pressed one of a card's options (or the Chief of Staff chose it from the recorded rules)."""
    lid = _by_card(db, entry_id)
    if lid:
        answer(db, lid, by, _option_words(option), choice=str(option.get("label") or ""))


def card_withdrawn(db: sqlite3.Connection, entry_id: int, why: str) -> None:
    """A card closed because what it asked about changed before an answer: the Chief records why,
    and the row never counts as an owner decision."""
    lid = _by_card(db, entry_id)
    if lid:
        answer(db, lid, CHIEF, why, state=WITHDRAWN)


def card_closed(db: sqlite3.Connection, entry_id: int, why: str, superseded_by: int | None = None) -> None:
    """A card closed without its buttons: replaced by a newer card (whose row then carries the
    answer), or answered in the owner's own words (the last words typed on it)."""
    lid = _by_card(db, entry_id)
    if not lid:
        return
    if superseded_by:
        newer = _by_card(db, superseded_by)
        answer(db, lid, CHIEF, why + (f" (question #{newer})" if newer else ""), state=REPLACED)
        return
    thread = json.loads(db.execute("SELECT thread_json FROM qa_ledger WHERE id = ?", (lid,)).fetchone()[0] or "[]")
    words = next((t["text"] for t in reversed(thread) if t.get("by") == OWNER), "")
    answer(db, lid, OWNER, words or why)


def card_thread(db: sqlite3.Connection, entry_id: int, by: str, text: str) -> None:
    """A follow-up typed on a card, or the Chief of Staff's reply to it."""
    lid = _by_card(db, entry_id)
    if lid:
        note(db, lid, by, text)


def daily_answers(db: sqlite3.Connection, project: str | None = None) -> dict[str, Any]:
    """Count actual answers by answer date, independent of the visible question list."""
    day = datetime.now(timezone.utc).date().isoformat()
    counts = {OWNER: 0, CHIEF: 0}
    for by, total in db.execute(
            "SELECT answered_by,COUNT(*) FROM qa_ledger WHERE state=? AND answered_utc>=? AND answered_utc<? "
            "AND (? IS NULL OR project=? OR project IS NULL) GROUP BY answered_by",
            (ANSWERED, day, day + "T99", project, project)):
        if by in counts:
            counts[by] = total
    return {"day": day, **counts}


def rows(db: sqlite3.Connection, project: str | None = None, *, limit: int = 500) -> list[dict[str, Any]]:
    """The ledger, newest question first; a project's own rows and those of no project."""
    where, params = ("WHERE project = ? OR project IS NULL", [project]) if project else ("", [])
    found = []
    for row in db.execute(f"SELECT * FROM qa_ledger {where} ORDER BY asked_utc DESC, id DESC LIMIT ?",
                          (*params, limit)).fetchall():
        item = dict(zip(row.keys(), tuple(row))) if hasattr(row, "keys") else dict(row)
        item["options"] = json.loads(item.pop("options_json") or "[]")
        item["thread"] = json.loads(item.pop("thread_json") or "[]")
        found.append(item)
    return found


def _first_line(text: str, *, asked_by: str = CHIEF) -> str:
    """A question's own sentence: a card's first line, or the last line of a Bot's message that
    asks something (its report comes first), without emphasis or the cut note."""
    lines = [line.strip().strip("*").strip() for line in (text or "").splitlines()]
    lines = [line for line in lines if line and line != CUT_MARK]
    if asked_by != CHIEF:
        asking = [line for line in lines if "?" in line]
        if asking:
            return asking[-1]
    return lines[0] if lines else ""


def digest(db: sqlite3.Connection, project: str | None, *, entries: int, question_chars: int,
           answer_chars: int) -> str:
    """The owner's earlier answers and the questions waiting for the owner, newest first, one
    line each, for the Chief of Staff to read before it asks the owner anything (owner,
    22 Nov 2026: "make the chief of staff review the questions and answer ledger before asking
    owner").  The numbers are the ledger's, which the owner sees on the Questions page."""
    where = "(state = 'open' OR (state = 'answered' AND answered_by = 'owner'))"
    params: list[Any] = []
    if project:
        where += " AND (project = ? OR project IS NULL)"
        params.append(project)
    lines = []
    for row in db.execute(f"SELECT id, asked_utc, branch, state, answered_utc, question, answer, choice, asked_by, entry_id "
                          f"FROM qa_ledger WHERE {where} ORDER BY asked_utc DESC, id DESC LIMIT ?",
                          (*params, entries)).fetchall():
        lid, asked, branch, state, answered, question, words, choice, asker, card = tuple(row)
        head = f"#{lid} ({(answered or asked or '')[:10]}, {branch or 'no task named'})"
        q = _first_line(question, asked_by=CHIEF if card else asker)[:question_chars]   # a card: its question
        if state == OPEN:
            lines.append(f"{head} WAITING for the owner: {q}")
        else:
            picked = f' chose "{choice}":' if choice else " answered:"
            lines.append(f"{head} {q} -> the owner{picked} {(words or '').strip()[:answer_chars]}")
    return "\n".join(lines) or "None recorded."


def project_decisions(db: sqlite3.Connection, project: str | None, *, question_chars: int,
                      answer_chars: int, skip: tuple[str, ...] = ()) -> list[str]:
    """Every answer the owner gave in this project's loop, oldest first, one line each with the
    branch it was asked on: the decisions every reviewer, Chief of Staff and fixer acts on, on
    any branch (owner, 2 Dec 2026: "i just want the decisions captured and acted upon"; "recorded
    decisions are project level (loop level) not branch level").  Until then an answer reached
    only the decision step that asked it, and the next review reported the decided behaviour
    again.  An answer that is only the label of the button pressed ("Queue", "Add it") carries no
    instruction and is left out, and so is a question containing one of ``skip`` (a confirmation
    such as starting a task or relaying an answer, not a product decision; owner, 6 Dec 2026)."""
    where, params = "state = ? AND answered_by = ?", [ANSWERED, OWNER]
    if project:
        where += " AND (project = ? OR project IS NULL)"
        params.append(project)
    rows = db.execute(f"SELECT id, answered_utc, branch, question, answer, choice, asked_by, entry_id FROM qa_ledger "
                      f"WHERE {where} ORDER BY answered_utc, id", params).fetchall()
    out = []
    for lid, answered, branch, question, words, choice, asker, card in rows:
        words = (words or "").strip()
        if not words or (choice and words == choice.strip()) or any(s in (question or "") or s in words for s in skip):
            continue
        q = _first_line(question, asked_by=CHIEF if card else asker)[:question_chars]
        picked = f' chose "{choice}":' if choice else " answered:"
        out.append(f"#{lid} ({(answered or '')[:10]}, {branch or 'no task named'}) {q} -> the owner{picked} "
                   f"{words[:answer_chars]}")
    return out


EVENT_QUESTION_CHARS = 2000   # loop_driver kept the last 2000 characters in the fixer_question event
CUT_MARK = "(The start of this question was not recorded.)"


def _marked(tail: str) -> str:
    rest = tail.split("\n", 1)[1].lstrip() if "\n" in tail else tail
    return f"{CUT_MARK}\n\n{rest}"


def keep_end(text: str, limit: int) -> str:
    """The end of a long message (a Bot's question comes last), starting at a whole line and
    marked as shortened, never mid-word."""
    return text if len(text) <= limit else _marked(text[-limit:])


def cut_start(text: str) -> str:
    """A question recorded without its start begins at its first whole line, marked as cut."""
    return text if len(text) < EVENT_QUESTION_CHARS - 1 else _marked(text)


def backfill(db: sqlite3.Connection) -> int:
    """Fill an empty ledger from the records kept before it existed: decision cards and their
    answers, and the Bots' questions the Chief of Staff answered.  Returns the rows written."""
    if db.execute("SELECT COUNT(*) FROM qa_ledger").fetchone()[0]:
        return 0
    written = 0
    for entry_id, utc, project, text, raw in db.execute(
            "SELECT id, utc, project, text, decision_json FROM conversation_entries "
            "WHERE kind = 'decision' AND decision_json IS NOT NULL ORDER BY id").fetchall():
        decision = json.loads(raw or "{}")
        labels = [str(o.get("label") or "") for o in decision.get("options") or []]
        branch, run_id = work_of(db, text, decision)
        lid = ask(db, project, branch, run_id, CHIEF, text, options=labels, utc=utc)
        db.execute("UPDATE qa_ledger SET entry_id = ? WHERE id = ?", (entry_id, lid))
        resolved = decision.get("resolved") or {}
        if resolved.get("choice"):
            option = next((o for o in decision.get("options") or [] if o.get("id") == resolved["choice"]), {})
            answer(db, lid, OWNER, _option_words(option), choice=str(option.get("label") or ""),
                   utc=resolved.get("utc"))
        elif resolved:
            answer(db, lid, CHIEF if resolved.get("superseded_by") else OWNER, str(resolved.get("note") or ""),
                   state=REPLACED if resolved.get("superseded_by") else ANSWERED, utc=resolved.get("utc"))
        written += 1
    for utc, project, branch, operator, detail in db.execute(
            "SELECT utc, repository, branch, operator, detail_json FROM events WHERE kind = 'fixer_question' "
            "ORDER BY id").fetchall():
        detail = json.loads(detail or "{}")
        if detail.get("needs_owner"):
            continue   # its card is in the ledger above, with the owner's answer
        lid = ask(db, project, branch, detail.get("run_id"), operator or "bot",
                  cut_start(str(detail.get("question") or "")), utc=utc)
        answer(db, lid, CHIEF, str(detail.get("answer") or ""), utc=utc)
        written += 1
    return written
