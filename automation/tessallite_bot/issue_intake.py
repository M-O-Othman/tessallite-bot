"""Open CRITICAL and HIGH records no work owns become fixes at the head of the queue (owner,
2 Dec 2026: "now we have a load of dropped issues, some are critical and high that are not
assigned any lanes, lanes are busy doing lower priority fixes").

On 2 Dec 70 CRITICAL and 212 HIGH records were open with nothing working on them: problems a
reviewer saw outside its lane ("waits for its own fix"), records left open on lanes that merged,
and older records nobody queued.  The queue held only the planned lanes, so nothing reached them.

Every ``[issue_intake] interval_minutes`` the intake reads the project's open records of
``severities`` from the Issue Hub and leaves out those some work owns:

- the record's branch has an open run, or a change task not yet finished (its lane works on it);
- a change task not yet finished names the record, or names a lane of a lanes file (a JSON
  file in the repository with ``lanes: [{"id", "issues"}]``) whose entry lists it.

The rest are grouped by the folder of the code they name, at most ``max_records`` to a change,
CRITICAL groups first, and queued with ``front`` so they start before every waiting lane.  Each
change goes through the routine's review, fix and merge like any other; its fixer marks the
records it fixed pending verification on its branch, and the merge closes them.
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import change_requests, conversation, events, issue_hub, loop_git, routines, scenario_runs
from .loop_adapters import settings
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["due", "run", "unowned", "groups"]

_LAST: dict[str, float] = {}          # project -> monotonic time of the last intake
_RUNNING: set[str] = set()
_GUARD = threading.Lock()
UNFINISHED = ("QUEUED", "ASSIGNED", "RUNNING", "BLOCKED")
ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _cfg() -> dict[str, Any]:
    return settings()["issue_intake"]


def due(coordinator: "Coordinator") -> list[tuple[str, Any]]:
    """(project, routine) pairs whose intake is due: an enabled loop routine that is switched on,
    has an integration branch, and whose repository has an Issue Hub project."""
    cfg = _cfg()
    if not cfg.get("enabled", False):
        return []
    every = float(cfg.get("interval_minutes", 30)) * 60
    out = []
    for scenario in coordinator.config.scenarios.values():
        if not (scenario.enabled and scenario.integration_branch):
            continue
        with coordinator._lock:
            if not routines.is_on(coordinator.db, scenario.name):
                continue
        for project in scenario.projects:
            if not coordinator.config.repository(project).issue_hub_project:
                continue
            if time.monotonic() - _LAST.get(project, -every) >= every and project not in _RUNNING:
                out.append((project, scenario))
    return out


def run(coordinator: "Coordinator") -> int:
    """Start the due intakes in the background (the Hub client takes seconds a call); returns how
    many started."""
    started = 0
    for project, scenario in due(coordinator):
        with _GUARD:
            if project in _RUNNING:
                continue
            _RUNNING.add(project)
            _LAST[project] = time.monotonic()
        threading.Thread(target=_intake, args=(coordinator, project, scenario), name=f"intake-{project}",
                         daemon=True).start()
        started += 1
    return started


def _intake(coordinator: "Coordinator", project: str, scenario: Any) -> None:
    try:
        records = _open_records(coordinator, project)
        tasks = change_requests._change_tasks(coordinator, project)
        owned_ids, owned_branches = _owned(coordinator, project, scenario, tasks)
        items = groups(unowned(records, owned_ids, owned_branches), int(_cfg().get("max_records", 6)))
        if not items:
            return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
        queued = [{"branch": _branch(folder, stamp, n), "change": _change(group), "track": _branch(folder, stamp, n),
                   "front": True} for n, (folder, group) in enumerate(items, 1)]
        done = change_requests.queue(coordinator, project, queued, routine=scenario.name)
        ids = [r["issue_id"] for _, group in items for r in group]
        with coordinator._lock:
            events.record(coordinator.db, "issue_intake", repository=project, scenario=scenario.name,
                          branches=done["queued"], records=ids)
            conversation.append(coordinator.db, project, "chief", _cfg()["announce"].strip().format(
                changes=len(done["queued"]), records=len(ids), severities="/".join(_cfg()["severities"]),
                branches=", ".join(f"**{b}**" for b in done["queued"])))
            coordinator.db.commit()
    except (issue_hub.HubError, ConfigError, OSError, ValueError) as exc:
        with coordinator._lock:
            events.record(coordinator.db, "issue_intake_failed", repository=project, scenario=scenario.name,
                          reason=str(exc)[:400])
            coordinator.db.commit()
    finally:
        with _GUARD:
            _RUNNING.discard(project)


def _open_records(coordinator: "Coordinator", project: str) -> list[dict[str, Any]]:
    """The project's open records of the intake's severities (raises HubError)."""
    repository = coordinator.config.repository(project)
    hub = issue_hub._settings()
    cfg = _cfg()
    selectors = ["--project", repository.issue_hub_project,
                 "--repository", repository.issue_hub_repository or repository.issue_hub_project]
    page, out = int(cfg.get("page", 200)), []
    for severity in cfg["severities"]:
        offset = 0
        while True:
            items = issue_hub._run([*repository.issue_hub_command, *selectors, "find", *selectors,
                                    "--status", "OPEN", "--severity", severity, "--limit", str(page),
                                    "--offset", str(offset)], int(hub.get("timeout_seconds", 60))).get("items") or []
            out += items
            offset += page
            if len(items) < page:
                break
    return out


def _owned(coordinator: "Coordinator", project: str, scenario: Any,
           tasks: list[dict[str, Any]]) -> tuple[set[str], set[str]]:
    """Record ids and branches some work owns."""
    pattern = re.compile(_cfg()["record_pattern"])
    branches = set(scenario_runs.active_subjects(coordinator, scenario.name, project))
    ids: set[str] = set()
    lanes: dict[str, dict[str, set[str]]] = {}   # lanes file -> lane id -> record ids
    root: Path | None = None
    for task in tasks:
        if task["state"] not in UNFINISHED:
            continue
        if task.get("branch"):
            branches.add(task["branch"])
        text = task.get("instruction") or ""
        ids.update(pattern.findall(text))
        files = re.findall(_cfg()["lanes_file_pattern"], text)
        lane = re.search(_cfg()["lane_pattern"], text)
        if not files or not lane:
            continue
        if root is None:
            root = Path(loop_git.rules_checkout(coordinator.config, project, scenario.name))
        for name in files:
            if name not in lanes:
                lanes[name] = _lanes(root / name, pattern)
            ids.update(lanes[name].get(lane.group(1), set()))
    return ids, branches


def _lanes(path: Path, pattern: re.Pattern[str]) -> dict[str, set[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = data.get("lanes") if isinstance(data, dict) else None
    return {str(e.get("id")): set(pattern.findall(json.dumps(e.get("issues") or [])))
            for e in entries or [] if isinstance(e, dict) and e.get("id")}


def unowned(records: list[dict[str, Any]], owned_ids: set[str], owned_branches: set[str]) -> list[dict[str, Any]]:
    """The open records no work owns, retired ones left out."""
    out = []
    for r in records:
        issue_id = str(r.get("issue_id") or "")
        if not issue_id or issue_id in owned_ids or r.get("is_retired") in (True, "true", "True"):
            continue
        if r.get("branch") and r["branch"] in owned_branches:
            continue
        out.append(r)
    return out


def groups(records: list[dict[str, Any]], size: int) -> list[tuple[str, list[dict[str, Any]]]]:
    """Records grouped by the folder of the code they name, ``size`` at most to a group; groups
    holding a CRITICAL record first, then the larger ones."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(records, key=lambda r: (ORDER.get(str(r.get("severity")), 4), str(r.get("issue_id")))):
        by.setdefault(issue_hub._folder(str(r.get("refs") or "")) or "unlocated", []).append(r)
    out = []
    for folder, rows in by.items():
        out += [(folder, rows[i:i + size]) for i in range(0, len(rows), max(1, size))]
    return sorted(out, key=lambda g: (min(ORDER.get(str(r.get("severity")), 4) for r in g[1]), -len(g[1]), g[0]))


def _branch(folder: str, stamp: str, n: int) -> str:
    """intake/<last three folders of the code>-<UTC stamp>-<n>"""
    area = re.sub(r"[^a-z0-9]+", "-", "/".join(folder.lower().split("/")[-3:])).strip("-") or "records"
    return f"{_cfg()['branch_prefix']}{area}-{stamp}-{n}"


def _change(group: list[dict[str, Any]]) -> str:
    cfg = _cfg()
    lines = "\n".join(cfg["record_line"].format(id=r.get("issue_id"), severity=r.get("severity"),
                                                title=str(r.get("title") or "")[:200], refs=r.get("refs") or "no location",
                                                branch=r.get("branch") or "no branch")
                      for r in group)
    return cfg["change"].strip().format(records=lines, pending=issue_hub._settings()["pending_status"])
