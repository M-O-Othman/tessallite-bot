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
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import conversation, harness_limits, service_state, team_names
from .content import load_toml

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["narrate", "sentence", "activity_line", "loop_board", "cleared_key", "service_flag"]

NARRATION_FILE = Path(__file__).resolve().parent / "data" / "narration.toml"
CURSOR = "narrator_cursor"
BATCH = 200
SEVERITY_ORDER = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def _templates() -> dict[str, Any]:
    return load_toml(NARRATION_FILE)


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


def _token(coordinator: "Coordinator", bot_id: str | None) -> str | None:
    if not bot_id:
        return None
    return team_names.bot_token(bot_id) if bot_id in coordinator.config.operators else bot_id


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
    if kind == "loop_activity" and not (event.get("plan_id") or detail.get("plan_id")):
        return None  # only a step that starts work is told; finishes are told by scenario_outcome
    adapter = _adapter(coordinator, detail.get("tool"))
    outcome = str(detail.get("outcome") or "")
    # a step that waits for the owner is a pause, not a failure (owner, 21 Nov 2026: a decision card
    # was told as "blocked: no reason was recorded")
    paused = kind == "scenario_outcome" and detail.get("next_event") == "$pause"
    failed = kind == "scenario_outcome" and not paused and (
        detail.get("next_event") == "$blocked" or outcome.lower() in {"failed", "error", "timeout"})
    if failed:
        outcome = "failed"
    if kind == "integration_trust":
        outcome = "trusted" if detail.get("trusted") else "untrusted"
    if kind == "scenario_enqueued" and detail.get("resumed"):
        outcome = "resumed"   # a paused run continues at its own step, not at a new review
    template = None
    keys = _key_candidates(kind, adapter, outcome)
    if paused:   # the outcome's own sentence first, then the general one for a pause
        keys = [k for k in keys if k != kind] + [f"{kind}:*:paused", kind]
    for key in keys:
        if key in templates["events"]:
            template = templates["events"][key]
            break
    if not template:
        return None
    scenario = coordinator.config.scenarios.get(detail.get("scenario") or "")
    evidence = _history(coordinator, detail.get("run_id")) if kind == "scenario_outcome" else {}
    values = {
        "branch": event.get("branch") or "",
        # a job not yet placed ("any") is told as such, not as a machine called "any"
        "machine": {"any": words["any_machine"]}.get(m := event.get("machine") or detail.get("machine") or "", m),
        # stored in the conversation: the Bot by id, named when the line is read (team_names.render)
        "bot": _token(coordinator, event.get("operator") or evidence.get("bot")) or words["bot_fallback"],
        "routine": (str(detail.get("scenario") or "").replace("_", " ") or words["routine_fallback"]),
        "integration": (scenario.integration_branch if scenario and scenario.integration_branch
                        else words["integration_fallback"]),
        "chief": coordinator.config.chief.display_name,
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
             "Blocked": "blocked", "Unknown": "unreachable", "Elsewhere": "elsewhere"}.get(status, "idle")
    if state in {"idle", "unreachable", "elsewhere"} or not card or not card.get("branch"):
        return lines[state if state in {"unreachable", "elsewhere"} else "idle"]
    template = lines.get(f"{state}:{card.get('purpose') or ''}") or lines.get(state) or lines["idle"]
    return template.format_map({"branch": card["branch"]})


def service_flag(config: Any) -> dict[str, Any] | None:
    """The drain or pause in force, with its sentences for the page (top bar, Bots, routines,
    summary); None while the service works normally.  Texts: [service] in narration.toml."""
    request = service_state.drain_request(config)
    if request is None:
        return None
    lines = _templates()["service"]
    key = "restart_pause" if request["mode"] == "restart" and request.get("then") == "pause" else request["mode"]
    return {**request, "label": lines[f"{key}:label"], "text": lines[key], "bot": lines.get(f"{key}:bot", lines["bot"]),
            "routine": lines.get(f"{key}:routine", lines["routine"])}


def loop_flag(coordinator: "Coordinator", project: str | None) -> dict[str, Any] | None:
    """The project's loop switched off (owner, 21 Nov 2026: "i stopped the loop but the drain flag
    is not shown"): every available routine of the project is off.  None while one is on, or the
    project has none.  Texts: [routine_off] in narration.toml."""
    names = [name for name, s in coordinator.config.scenarios.items()
             if s.enabled and (not project or project in s.projects)]
    if not names:
        return None
    marks = ",".join("?" * len(names))
    rows = coordinator.db.execute(
        f"SELECT scenario, is_on, actor, updated_utc FROM routine_switches WHERE scenario IN ({marks})",
        names).fetchall()
    if any(r["is_on"] for r in rows):
        return None
    latest = max(rows, key=lambda r: r["updated_utc"], default=None)
    lines = _templates()["routine_off"]
    routines = ", ".join(n.replace("_", " ") for n in sorted(names))
    return {"mode": "off", "label": lines["label"], "text": lines["text"].format(routines=routines),
            "since": latest["updated_utc"] if latest else None, "by": latest["actor"] if latest else None}


def cleared_key(project: str) -> str:
    """Conversation state: when the owner last cleared completed branches from the panel."""
    return f"loop_cleared:{project}"


def loop_board(coordinator: "Coordinator", runs: list[dict[str, Any]], *, include_history: bool = True) -> list[dict[str, Any]]:
    """The newest run of each branch in each routine, told as one plain line.

    ``runs`` are routine runs newest first, each with the ``adapter`` of its current
    step.  Used by the right panel and the live network; no identifiers in ``line``.
    """
    from . import loop_history, routines
    templates = _templates()
    projects = {run["project"] for run in runs}
    project = next(iter(projects)) if len(projects) == 1 else None
    series = loop_history.review_series(coordinator, project=project) if include_history and runs else {}
    lines, words = templates["loop"], templates["words"]
    chief = coordinator.config.chief.display_name
    cards = conversation.open_run_cards(coordinator.db, project)
    now = datetime.now(timezone.utc)
    switched_on: dict[str, bool] = {}
    retries: dict[tuple[str, str], datetime | None] = {}
    cleared: dict[str, str] = {}
    seen: set[tuple[str, str, str]] = set()
    board = []
    # branches whose change a Bot is making now: a stopped run there is being dealt with
    making = {(r["project"], r["branch"]): r["executor"] or _bot(coordinator, r["assignee"]) or words["bot_fallback"]
              for r in coordinator.db.execute(
                  "SELECT project, branch, executor, assignee FROM work_tasks WHERE source_key GLOB 'change:*' "
                  "AND state IN ('RUNNING','ASSIGNED')").fetchall()}
    for run in runs:
        key = (run["project"], run["scenario"], run["subject"])
        if key in seen:
            continue
        seen.add(key)
        state, adapter = run["state"], run.get("adapter") or ""
        if state == "SUPERSEDED":
            continue   # withdrawn or replaced: the branch is not in the loop
        if run["project"] not in cleared:
            cleared[run["project"]] = conversation.state_get(coordinator.db, cleared_key(run["project"])) or ""
        if state == "DONE" and run["updated_utc"] <= cleared[run["project"]]:
            continue   # cleared from the panel; its history and the day's counts keep it
        context = run.get("context") or {}
        scenario = coordinator.config.scenarios.get(run["scenario"])
        evidence = _history(coordinator, run["id"]) if state in {"BLOCKED", "PAUSED"} else {}
        values = {
            "chief": chief,
            "bot": _bot(coordinator, context.get("loop_bot")) or words["bot_fallback"],
            "severities": _severities(context.get("counts"), words),
            "integration": (scenario.integration_branch if scenario and scenario.integration_branch
                            else words["integration_fallback"]),
            "routine": run["scenario"].replace("_", " "),
            "reason": str(evidence.get("error") or evidence.get("reason") or words["reason_fallback"])[:200],
        }
        if run["scenario"] not in switched_on:
            switched_on[run["scenario"]] = routines.is_on(coordinator.db, run["scenario"])
        # a claimed step whose job has not started is waiting for its tool (the reviewer
        # takes one branch at a time), not being worked on
        plan = coordinator.plan(context["loop_plan"]) if state == "RUNNING" and context.get("loop_plan") else None
        waiting = bool(plan and plan.jobs and all(j.state == "QUEUED" for j in plan.jobs))
        # a review step runs the fixer's named tests first, without the reviewer (12 Dec 2026: two
        # branches running their tests read "Being reviewed by GPT" while GPT reviewed a third)
        testing = state == "RUNNING" and context.get("loop_plan_stage") == "tests"
        maker = making.get((run["project"], run["subject"])) if state in {"BLOCKED", "PAUSED"} else None
        values["maker"] = maker or words["bot_fallback"]
        behind = context.get("behind_queue") if state == "QUEUED" else None
        if behind:
            values["marker"] = behind.get("marker", "")
            values["rounds"] = behind.get("rounds", "?")
        decision_id = cards.get(run["id"])
        hold = context.get("hold_until") if state == "QUEUED" else None
        held = bool(hold and datetime.fromisoformat(hold) > now)
        next_check = None
        if maker:
            template = lines["CHANGING"]
        elif behind:
            template = lines["behind_queue"]
        elif state == "QUEUED" and not switched_on[run["scenario"]]:
            template = lines["paused_routine"]
        elif state == "PAUSED" and not decision_id:
            values["step"] = run["event"].replace("_", " ")
            template = lines["paused_without_card"]
        elif held:
            reset = datetime.fromisoformat(hold)
            resource = (run["project"], adapter)
            if resource not in retries:
                retries[resource] = harness_limits.retry_schedule(coordinator.config, *resource)
            next_check = min(reset, retries[resource] or reset)
            values["reset"] = reset.astimezone(timezone.utc).strftime("%d %b %H:%M UTC")
            values["check"] = next_check.astimezone(timezone.utc).strftime("%d %b %H:%M UTC")
            template = lines["provider_hold"]
            if next_check <= datetime.now(timezone.utc):
                template = lines["provider_eligible"]
                next_check = None
            elif next_check < reset:
                template = lines["provider_recheck"]
        elif waiting:
            template = lines.get("WAITING:tests" if testing else f"WAITING:{adapter}") or lines["WAITING"]
        elif testing:
            template = lines["RUNNING:tests"]
        else:
            template = lines.get(f"{state}:{adapter}") or lines.get(state) or lines["QUEUED:gpt_bridge"]
        history = series.get(key, [])
        reviews = history[-1]["total"] if history else 0
        board.append({
            "branch": run["subject"], "routine": run["scenario"], "project": run["project"],
            "state": state, "adapter": adapter, "step": run["event"], "updated": run["updated_utc"],
            "bot": context.get("loop_bot") if state == "RUNNING" and adapter == "fixer_bot" else None,
            "integration": bool(scenario and scenario.integration_branch == run["subject"]),
            "line": template.format_map(values), "reviews": reviews,
            "series": [item["counts"] for item in history],
            "decision_id": decision_id, "waiting": waiting,
            "plan_id": context.get("loop_plan") if state == "RUNNING" else None,
            "held": held, "next_check": next_check.isoformat() if next_check else None,
            "testing": testing,
            "merged": state == "DONE" and adapter == "chief_merge",
            "tone": ("active" if maker else "attention" if state in {"BLOCKED", "PAUSED"} else
                     "active" if state == "RUNNING" and not waiting else "done" if state == "DONE" else "waiting"),
        })
    return board
