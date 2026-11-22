"""An owner question on the integration branch parks its findings (owner, 21 Nov 2026, Q11).

Nothing merges into the integration branch until it is trusted at its tip.  When its fixer holds
a fix for a decision only the owner can make, waiting for the answer would hold every converged
branch too (on 21 Nov 2026 four lanes waited six and a half hours).  Instead the question is
parked:

* the open tracker records the held fix covers (the integration branch's carried records and
  the review's own) are parked, the run ends, and the integration branch is trusted at its
  current tip with those records carried;
* converged branches merge, each merge reviewed as usual; a parked record counts neither for the
  integration branch's convergence nor in a fixer's carried list while it waits;
* the owner answers on the same decision card.  The answer unparks the records: with no
  integration run active a new run starts at the parked fix step on the current tip, with the
  report, the records and the answer; otherwise the integration branch's next fix gets the
  answer, and its carried records (no longer parked) send it there.

A question is parked only when it is safe: the records are known (the tracker answered and
holds at least one) and the integration branch is still at the commit the fixer was given.
Otherwise the run waits for the owner as before.

The parked questions live in the conversation state under ``parked:<scenario>:<project>``, so a
restart keeps them.  Texts: data/loop_prompts.toml ``[parked]``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from . import conversation, issue_hub, scenario_runs
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["enabled", "park", "parked_ids", "waiting", "holds", "answer", "take_answer"]

# copied from the parked run to the run its answer starts: the review the fix answers
_CARRIED_CONTEXT = ("report_path", "counts", "hub_records")


def _settings() -> dict[str, Any]:
    from . import loop_adapters   # loop_adapters reads parked records: imported when used
    return loop_adapters.settings()


def enabled() -> bool:
    return bool(_settings().get("park_integration_questions", False))


def _key(scenario: str, project: str) -> str:
    return f"parked:{scenario}:{project}"


def _load(coordinator: "Coordinator", scenario: str, project: str) -> dict[str, dict[str, Any]]:
    with coordinator._lock:
        raw = conversation.state_get(coordinator.db, _key(scenario, project))
    return json.loads(raw) if raw else {}


def _save(coordinator: "Coordinator", scenario: str, project: str, entries: dict[str, dict[str, Any]]) -> None:
    with coordinator._lock:
        conversation.state_set(coordinator.db, _key(scenario, project), json.dumps(entries) if entries else None)
        coordinator.db.commit()


def park(coordinator: "Coordinator", task: dict[str, Any], *, records: list[str], tip: str,
         bot_name: str, verdict: dict[str, Any], resume_from: dict[str, Any] | None) -> None:
    """The paused run ``task`` ends; its records wait for the owner; merges go on."""
    texts = _settings()["parked"]
    entries = _load(coordinator, task["scenario"], task["project"])
    entries[str(task["run_id"])] = {
        "branch": task["branch"], "event": task["event"], "sha": tip, "records": records,
        "bot": bot_name, "options": verdict.get("options", []), "why": str(verdict.get("reason") or "")[:400],
        "resume_from": resume_from, "answer": None,
        "since": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save(coordinator, task["scenario"], task["project"], entries)
    listed = ", ".join(records)
    scenario_runs.finish_paused(coordinator, task["run_id"], texts["history"].format(records=listed),
                                outcome="parked", by="loop")
    scenario_runs.set_trust(coordinator, task["scenario"], task["project"], task["branch"], trusted=True,
                            sha=tip, reason=texts["trust"].format(records=listed))
    # the review converged but for the parked records: the fixed ones are verified (owner, 22 Nov 2026)
    issue_hub.close_fixed_later(coordinator, task["project"], task["branch"],
                                issue_hub._settings()["closed_trust"].format(branch=task["branch"], sha=tip))
    with coordinator._lock:
        conversation.append(coordinator.db, task["project"], "chief",
                            texts["said"].format(bot=bot_name, branch=task["branch"], records=listed))
        coordinator.db.commit()


def parked_ids(coordinator: "Coordinator", scenario: str, project: str) -> set[str]:
    """Records waiting for the owner's answer: left out of convergence and of fixers' lists."""
    return {r for e in _load(coordinator, scenario, project).values() if e["answer"] is None for r in e["records"]}


def waiting(coordinator: "Coordinator", scenario: str, project: str) -> list[dict[str, Any]]:
    """Parked questions still unanswered, as (run id, entry)."""
    return [{"run_id": int(run_id), **e} for run_id, e in _load(coordinator, scenario, project).items()
            if e["answer"] is None]


def holds(coordinator: "Coordinator", run: dict[str, Any]) -> bool:
    """``run`` is a parked question still waiting for the owner."""
    entry = _load(coordinator, run["scenario"], run["project"]).get(str(run["id"]))
    return entry is not None and entry["answer"] is None


def answer(coordinator: "Coordinator", run: dict[str, Any], question: str, text: str,
           tip: str | None) -> dict[str, Any]:
    """The owner answered a parked question: its records are unparked and the fix goes on.

    ``tip``: the integration branch's remote tip now.  Returns the run that carries the answer
    (a new one at the parked fix step, or the integration branch's active run)."""
    scenario, project, branch = run["scenario"], run["project"], run["subject"]
    entries = _load(coordinator, scenario, project)
    entry = entries[str(run["id"])]
    given = {"question": question, "answer": text, "by": "the owner"}
    with coordinator._lock:
        active = coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "AND state IN ('QUEUED','RUNNING','PAUSED')", (scenario, project, branch)).fetchone()
    merging = _merge_running(coordinator, scenario, project)
    if active or merging:
        # the integration branch is under review or fix, or a merge is about to move it (a fix
        # started now would race the merge's push): its next fix takes the answer, and the
        # unparked records send the review after the merge to that fix
        entries[str(run["id"])] = {**entry, "answer": given}
        _save(coordinator, scenario, project, entries)
        # the integration branch's run carries the answer (the parked run while a merge goes on)
        return scenario_runs.get(coordinator, active["id"]) if active else run
    if tip is None:   # checked first: the question stays parked and can be answered again
        raise ConfigError(f"{branch} cannot be read; the answer could not start its fix")
    del entries[str(run["id"])]
    _save(coordinator, scenario, project, entries)
    old = run.get("context") or {}
    context = {k: old[k] for k in _CARRIED_CONTEXT if old.get(k) is not None}
    context.update({"fixer_answer": given, "head_sha": tip, "enrolled_by": "the owner's answer to a parked question",
                    "resume_from": entry["resume_from"] if tip == entry["sha"] else None})
    scenario_runs.set_trust(coordinator, scenario, project, branch, trusted=False, sha=tip,
                            reason=_settings()["parked"]["unparked"].format(records=", ".join(entry["records"])))
    return scenario_runs.enqueue(coordinator, scenario, project, branch, sha=tip, start_event=entry["event"],
                                 context=context)


def _merge_running(coordinator: "Coordinator", scenario: str, project: str) -> Any:
    """A run of this routine whose claimed step merges into the integration branch, or None."""
    merge_events = scenario_runs.merge_events(coordinator, scenario)
    if not merge_events:
        return None
    with coordinator._lock:
        return coordinator.db.execute(
            f"SELECT id FROM scenario_runs WHERE scenario = ? AND project = ? AND state = 'RUNNING' "
            f"AND event IN ({','.join('?' * len(merge_events))})", (scenario, project, *merge_events)).fetchone()


def take_answer(coordinator: "Coordinator", task: dict[str, Any]) -> dict[str, Any] | None:
    """An owner's answer to a parked question of this branch, given once to its next fix."""
    entries = _load(coordinator, task["scenario"], task["project"])
    answered = [run_id for run_id, e in entries.items() if e["branch"] == task["branch"] and e["answer"]]
    if not answered:
        return None
    given = entries.pop(answered[0])["answer"]
    _save(coordinator, task["scenario"], task["project"], entries)
    return given
