"""Turn recorded events into conversation event chips (spec D5).

Deterministic: each event is matched to a sentence in ``data/narration.toml`` and
filled from the event and its routine history.  No model is called, so a chip is
fast and cannot invent anything.  A cursor in ``conversation_state`` remembers the
last narrated event; the first run starts at the newest event, so history is not
replayed into the conversation.  An identical sentence repeated within the same
project is written once.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import conversation

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["narrate", "sentence", "activity_line"]

NARRATION_FILE = Path(__file__).resolve().parent / "data" / "narration.toml"
CURSOR = "narrator_cursor"
BATCH = 200
SEVERITY_ORDER = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def _templates() -> dict[str, Any]:
    return tomllib.loads(NARRATION_FILE.read_text(encoding="utf-8"))


def _history(coordinator: "Coordinator", run_id: Any) -> dict[str, Any]:
    """Evidence of the newest recorded step of a routine run."""
    if not run_id:
        return {}
    row = coordinator.db.execute(
        "SELECT evidence_json FROM scenario_history WHERE run_id = ? ORDER BY id DESC LIMIT 1", (run_id,)
    ).fetchone()
    return json.loads(row["evidence_json"]) if row else {}


def _severities(counts: Any, words: dict[str, str]) -> str:
    if not isinstance(counts, dict):
        return words["no_findings"]
    parts = [f"{int(counts[s])} {s}" for s in SEVERITY_ORDER if int(counts.get(s) or 0)]
    return ", ".join(parts) if parts else words["no_findings"]


def _adapter(coordinator: "Coordinator", tool: str | None) -> str:
    definition = coordinator.config.tools.get(tool or "")
    return definition.adapter if definition else (tool or "")


def _bot(coordinator: "Coordinator", name: str | None) -> str | None:
    if not name:
        return None
    operator = coordinator.config.operators.get(name)
    return operator.display_name if operator else name


def _key_candidates(kind: str, adapter: str, outcome: str) -> list[str]:
    keys = []
    if adapter and outcome:
        keys.append(f"{kind}:{adapter}:{outcome}")
    if adapter:
        keys.append(f"{kind}:{adapter}")
    if outcome:
        keys.extend([f"{kind}:*:{outcome}", f"{kind}:{outcome}"])
    keys.append(kind)
    return keys


def sentence(coordinator: "Coordinator", event: dict[str, Any],
             templates: dict[str, Any] | None = None) -> str | None:
    """The chip sentence for one event, or None when the event is silent."""
    templates = templates or _templates()
    words = templates["words"]
    detail = event.get("detail") or {}
    kind = event["kind"]
    adapter = _adapter(coordinator, detail.get("tool"))
    outcome = str(detail.get("outcome") or "")
    failed = kind == "scenario_outcome" and (
        detail.get("next_event") in {"$blocked", "$pause"} or outcome.lower() in {"failed", "error", "timeout"})
    if failed:
        outcome = "failed"
    if kind == "integration_trust":
        outcome = "trusted" if detail.get("trusted") else "untrusted"
    template = None
    for key in _key_candidates(kind, adapter, outcome):
        if key in templates["events"]:
            template = templates["events"][key]
            break
    if not template:
        return None
    scenario = coordinator.config.scenarios.get(detail.get("scenario") or "")
    evidence = _history(coordinator, detail.get("run_id")) if kind == "scenario_outcome" else {}
    values = {
        "branch": event.get("branch") or "",
        "machine": event.get("machine") or detail.get("machine") or "",
        "bot": _bot(coordinator, event.get("operator") or evidence.get("bot")) or words["bot_fallback"],
        "routine": (str(detail.get("scenario") or "").replace("_", " ") or words["routine_fallback"]),
        "integration": (scenario.integration_branch if scenario and scenario.integration_branch
                        else words["integration_fallback"]),
        "severities": _severities(evidence.get("counts"), words),
        "reason": str(evidence.get("error") or detail.get("reason") or detail.get("error")
                      or words["reason_fallback"])[:240],
    }
    return template.format_map(values).strip()


def _details(event: dict[str, Any]) -> dict[str, Any]:
    detail = event.get("detail") or {}
    keep = {k: detail[k] for k in ("scenario", "run_id", "tool", "outcome", "sha", "plan_id") if k in detail}
    for key in ("plan_id", "job_id", "machine"):
        if event.get(key):
            keep[key] = event[key]
    keep["event_id"] = event["id"]
    return keep


def narrate(coordinator: "Coordinator") -> int:
    """Write chips for events recorded since the last pass; returns how many were written."""
    with coordinator._lock:
        db = coordinator.db
        cursor = conversation.state_get(db, CURSOR)
        if cursor is None:
            newest = db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM events").fetchone()["m"]
            conversation.state_set(db, CURSOR, str(newest))
            db.commit()
            return 0
        rows = db.execute("SELECT * FROM events WHERE id > ? ORDER BY id LIMIT ?",
                          (int(cursor), BATCH)).fetchall()
        if not rows:
            return 0
        templates = _templates()
        written = 0
        last_text: dict[str | None, str] = {}
        for row in rows:
            event = dict(row)
            event["detail"] = json.loads(event.pop("detail_json") or "{}")
            text = sentence(coordinator, event, templates)
            project = event.get("repository")
            if text:
                if project not in last_text:
                    previous = db.execute(
                        "SELECT text FROM conversation_entries WHERE kind = 'event' AND "
                        "project IS ? ORDER BY id DESC LIMIT 1", (project,)).fetchone()
                    last_text[project] = previous["text"] if previous else ""
                if text != last_text[project]:
                    conversation.append(db, project, "event", text, details=_details(event),
                                        source_event=event["id"])
                    last_text[project] = text
                    written += 1
            conversation.state_set(db, CURSOR, str(event["id"]))
        db.commit()
        return written


def activity_line(status: str, card: dict[str, Any] | None) -> str:
    """The team column's one sentence for a member, from its current or latest job card."""
    lines = _templates()["activity"]
    state = {"Working": "running", "Queued": "queued", "Waiting": "waiting", "Completed": "done",
             "Blocked": "blocked", "Unknown": "unreachable"}.get(status, "idle")
    if state in {"idle", "unreachable"} or not card or not card.get("branch"):
        return lines["unreachable" if state == "unreachable" else "idle"]
    template = lines.get(f"{state}:{card.get('purpose') or ''}") or lines.get(state) or lines["idle"]
    return template.format_map({"branch": card["branch"]})
