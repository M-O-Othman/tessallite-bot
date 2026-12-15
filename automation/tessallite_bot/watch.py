"""The Chief of Staff's watch over running work: what is wrong, from the bot's own records.

Every ``[chief] watch_interval_minutes`` the scheduler starts one watch, and at once when a job
fails or is blocked (owner, 20 Nov 2026: a failed fix sat unreported for an hour): the records are
read for problems (a routine run blocked, or paused for the owner too long; a job running past its
harness's time limit; a failed job, not one the loop retries as a provider error; a machine not
answering), each problem not
reported before goes to the Chief of Staff, which fixes, tells or asks through its usual actions
(chief_front), and the problem is remembered so it is reported once. Nothing is reported when
nothing is wrong. Limits and the instructions to the Chief: data/watch.toml.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import conversation, events, loop_git
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["findings", "run", "maybe_start", "settings", "due_now", "DUE"]

LOG = logging.getLogger(__name__)
LAST_RUN = "watch:last_run"
SEEN = "watch:seen"
DUE = "watch:due"   # a job failed or was blocked: the next scheduler pass starts the watch
_running = threading.Lock()


def settings(config: Any = None) -> dict[str, Any]:
    """data/watch.toml, with the limits the configuration's [watch] section sets."""
    data = tomllib.loads((Path(__file__).with_name("data") / "watch.toml").read_text(encoding="utf-8"))
    if config is not None:
        data["limits"] = {**data["limits"], **config.watch}
    return data


def _utc(text: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def _finding(key: str, project: str | None, kind: str, text: str) -> dict[str, Any]:
    return {"key": key, "project": project, "kind": kind, "text": text}


def _last_note(db, run_id: int) -> str:
    """The run's last recorded reason (a release or an activity line), for the report."""
    for row in db.execute("SELECT detail_json FROM events WHERE kind IN ('scenario_task_released', 'loop_activity') "
                          "ORDER BY id DESC LIMIT 50"):
        detail = json.loads(row["detail_json"] or "{}")
        if detail.get("run_id") == run_id:
            return str(detail.get("reason") or detail.get("text") or "")
    return ""


def _runs(coordinator: "Coordinator", now: datetime, limits: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    cards = conversation.open_run_cards(coordinator.db)
    paused_after = timedelta(minutes=int(limits["paused_after_minutes"]))
    for run in coordinator.db.execute("SELECT id, scenario, project, subject, state, event, updated_utc, "
                                      "context_json FROM scenario_runs WHERE state IN ('BLOCKED', 'PAUSED')"):
        if run["state"] == "PAUSED" and now - (_utc(run["updated_utc"]) or now) < paused_after:
            continue
        note = _last_note(coordinator.db, run["id"])
        what = "is blocked" if run["state"] == "BLOCKED" else (
            "has waited for the owner" if run["id"] in cards else "is paused without an open question")
        context = json.loads(run["context_json"] or "{}")
        out.append(_finding(
            f"run:{run['id']}:{run['state']}:{run['updated_utc']}", run["project"], f"run_{run['state'].lower()}",
            f"Routine {run['scenario']} (run {run['id']}): {run['subject']} {what} at step {run['event']} "
            f"since {run['updated_utc'][:16]} UTC" + (f"; last note: {note}" if note else "")))
        out[-1]["branch"] = run["subject"]
        out[-1]["known_sha"] = context.get("head_sha") or context.get("submitted_sha")
    return out


def _note_new_commits(coordinator: "Coordinator", found: list[dict[str, Any]]) -> None:
    """A blocked run whose branch has moved since is reported again, as one that can go back in.

    Git runs here without the coordinator's lock; a project with no local checkout, or a fetch
    that fails, leaves its findings as they are."""
    heads: dict[str, str | None] = {}
    for item in found:
        if item["kind"] != "run_blocked" or not item.get("known_sha"):
            continue
        project = item["project"]
        if project not in heads:
            try:
                repo = loop_git.local_checkout(coordinator.config, project)
                loop_git.fetch(repo)
                heads[project] = repo
            except ConfigError:
                heads[project] = None
        if not heads[project]:
            continue
        sha = loop_git.remote_sha(heads[project], item["branch"])
        # where the branch is now, so the Chief need not guess (a run that could not fetch its
        # branch is ready again once the branch is back at the commit it had)
        if sha is None:
            item["text"] += f"; {item['branch']} is not on the remote now"
        elif sha == item["known_sha"].lower():
            item["text"] += (f"; {item['branch']} is on the remote at the commit the run had "
                             f"({sha[:12]}): adding it again resumes the run")
        else:
            item["key"] += f":moved:{sha}"
            item["kind"] = "run_blocked_moved"
            item["text"] += (f"; {item['branch']} has new commits since it was blocked (now {sha[:12]}, "
                             f"the run had {item['known_sha'][:12]}), so it can be added to the routine again")


def _overdue_jobs(coordinator: "Coordinator", now: datetime, limits: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    grace = timedelta(minutes=int(limits["overdue_grace_minutes"]))
    for job in coordinator.db.execute("SELECT id, machine, agent, repository, operator FROM jobs WHERE state = 'RUNNING'"):
        started = coordinator.db.execute("SELECT utc FROM events WHERE kind = 'job_started' AND job_id = ? "
                                         "ORDER BY id DESC LIMIT 1", (job["id"],)).fetchone()
        agent = coordinator.config.agents.get(job["agent"])
        began = _utc(started["utc"]) if started else None
        if not agent or not agent.timeout_seconds or not began \
                or now - began < timedelta(seconds=agent.timeout_seconds) + grace:
            continue   # no time limit for this harness, or still within it
        who = job["operator"] or f"{job['agent']} on {job['machine']}"
        out.append(_finding(
            f"job:{job['id']}:overdue", job["repository"], "job_overdue",
            f"Job {job['id']} ({who}) has been running since {began.isoformat()[:16]} UTC, past its "
            f"{agent.timeout_seconds // 60}-minute limit"))
    return out


def _failures(coordinator: "Coordinator", now: datetime, limits: dict[str, Any]) -> list[dict[str, Any]]:
    """Failed and blocked jobs, one finding per error, whichever Bots it struck: the loop hands a
    failed step to the next free Bot, so the same refusal is one problem, not one per Bot.  Left
    out: a provider error the loop retries by itself (rate or usage limit, capacity), and a
    failure already settled by a later job of the same kind on the branch (events.settled)."""
    from .loop_adapters import transient_error

    since = (now - timedelta(hours=int(limits["failure_window_hours"]))).isoformat()
    default = coordinator.config.default_repository()
    fallback = default.name if default else None
    groups: dict[tuple[str | None, str], list[tuple[Any, dict[str, Any]]]] = {}
    for row in coordinator.db.execute(
            "SELECT e.job_id, e.utc, COALESCE(j.repository,e.repository) AS repository, e.branch, e.operator, e.detail_json, j.agent, j.purpose "
            "AS job_purpose, j.branch AS job_branch FROM events e "
            "LEFT JOIN jobs j ON j.id = e.job_id WHERE e.kind IN ('job_finished', 'job_failed', 'job_blocked') "
            "AND e.utc >= ? ORDER BY e.id", (since,)):
        detail = json.loads(row["detail_json"] or "{}")
        error = str(detail.get("error") or "").strip()
        if error and not transient_error({"commands": [{"argv": ["<agent>"], "output": error}]}) \
                and not events.settled(coordinator.db, row["job_branch"], row["job_purpose"], row["utc"],
                                       repository=row["repository"], default=fallback):
            groups.setdefault((row["repository"] or fallback, error[:160]), []).append((row, detail))
    out = []
    for (project, error), rows in groups.items():
        if len(rows) < int(limits["failures_to_report"]):
            continue
        latest, detail = rows[-1]
        who = ", ".join(sorted({r["operator"] or r["agent"] or "?" for r, _ in rows}))
        what = (detail.get("purpose") or "job") + (f" on {latest['branch']}" if latest["branch"] else "")
        digest = hashlib.sha1(json.dumps([project, error]).encode()).hexdigest()[:12]
        # the day of the latest failure is part of the key: the same failure coming back weeks
        # later, or still failing the next day, is reported again rather than counted as known
        out.append(_finding(
            f"failure:{digest}:{latest['utc'][:10]}", project, "job_failure",
            f"{who}: {len(rows)} job(s) failed in the last {limits['failure_window_hours']} hours, the latest a "
            f"{what} at {latest['utc'][11:16]} UTC, with: {str(detail.get('error'))[:400]} "
            f"(jobs {', '.join(r['job_id'] for r, _ in rows[-4:])})"))
    return out


def _unreachable(coordinator: "Coordinator", now: datetime) -> list[dict[str, Any]]:
    interval = max(coordinator.config.chief.watch_interval_minutes, 1)
    since = (now - timedelta(minutes=interval)).isoformat()
    out = []
    for row in coordinator.db.execute("SELECT machine, MAX(utc) AS utc FROM events WHERE kind = 'machine_unreachable' "
                                      "AND utc >= ? GROUP BY machine", (since,)):
        out.append(_finding(f"unreachable:{row['machine']}:{row['utc'][:13]}", None, "machine_unreachable",
                            f"Machine {row['machine']} did not answer (last at {row['utc'][:16]} UTC)"))
    return out


def findings(coordinator: "Coordinator", now: datetime | None = None) -> list[dict[str, Any]]:
    """Every problem the records show now, reported or not."""
    now = now or datetime.now(timezone.utc)
    limits = settings(coordinator.config)["limits"]
    with coordinator._lock:
        found = (_runs(coordinator, now, limits) + _overdue_jobs(coordinator, now, limits)
                 + _failures(coordinator, now, limits) + _unreachable(coordinator, now))
    _note_new_commits(coordinator, found)
    return found


def run(coordinator: "Coordinator", now: datetime | None = None) -> int:
    """Hand the problems not reported before to the Chief of Staff; returns how many."""
    from .web import chief_front   # the Chief's reply path; imported late (web imports this package)

    cfg = settings(coordinator.config)
    with coordinator._lock:
        seen = json.loads(conversation.state_get(coordinator.db, SEEN) or "[]")
    fresh = [f for f in findings(coordinator, now) if f["key"] not in seen]
    by_project: dict[str | None, list[dict[str, Any]]] = {}
    for item in fresh:
        project = item["project"] if item["project"] in coordinator.config.repositories else None
        by_project.setdefault(project, []).append(item)
    reported = 0
    for project, items in by_project.items():
        if chief_front.pending(coordinator, project):
            continue   # the owner is talking to the Chief there: report at the next watch
        message = (cfg["prompt"]["instructions"].strip() + "\n\n"
                   + "\n".join(f"- {item['text']}" for item in items))
        chief_front.respond(coordinator, project, message, source="watch")
        seen.extend(item["key"] for item in items)
        reported += len(items)
    with coordinator._lock:
        conversation.state_set(coordinator.db, SEEN, json.dumps(seen[-int(cfg["limits"]["remember"]):]))
        coordinator.db.commit()
    return reported


def due_now(db) -> None:
    """A job failed or was blocked: the watch runs at the scheduler's next pass, not at the hour.
    The caller commits."""
    conversation.state_set(db, DUE, "1")


def maybe_start(coordinator: "Coordinator", now: datetime | None = None) -> bool:
    """Start a watch in the background when one is due (the interval passed, or a job failed);
    the scheduler pass never waits for it."""
    minutes = coordinator.config.chief.watch_interval_minutes
    if minutes <= 0:
        return False
    now = now or datetime.now(timezone.utc)
    with coordinator._lock:
        last = _utc(conversation.state_get(coordinator.db, LAST_RUN))
        failed = bool(conversation.state_get(coordinator.db, DUE))
        if not failed and last and now - last < timedelta(minutes=minutes):
            return False
        if not _running.acquire(blocking=False):
            return False   # a watch is running; the mark stays for the next pass
        conversation.state_set(coordinator.db, DUE, None)
        conversation.state_set(coordinator.db, LAST_RUN, now.isoformat())
        coordinator.db.commit()

    def work() -> None:
        try:
            run(coordinator)
        except Exception:  # pragma: no cover - the watch must never stop the scheduler
            LOG.exception("the watch over running work failed")
        finally:
            _running.release()

    threading.Thread(target=work, name="chief-watch", daemon=True).start()
    return True
