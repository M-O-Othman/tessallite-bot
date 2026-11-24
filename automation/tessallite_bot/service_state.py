"""A clean stop and resume of the service, instead of killing it.

``drain`` asks the running service to hold new work while the work already running finishes and
is collected.  A pause holds everything (no job is dispatched, no routine step starts); a restart
holds only routine steps that run in the service (decisions, merges): jobs and the steps that run
as jobs keep starting, since they outlive the restart (owner, 22 Nov 2026).  Then:

* ``restart``: once no routine step runs in the service (a merge, a decision, reading a result),
  the web service exits with ``RESTART_STATUS``; jobs on the machines run on (they are detached
  from the service and collected after it starts again), so the restart does not wait for them
  (owner, 21 Nov 2026: a restart never waits behind long jobs).  Its supervisor
  (systemd ``Restart=on-failure``, or the container's entry loop) starts it again, with the code
  now in the checkout.  The request is cleared on that exit, and at start in case the service
  was stopped some other way.
* ``pause``: the service stays idle, also across restarts, until ``resume``.  A restart asked
  while paused (a deployment with new code) restarts the service and leaves it paused.

The request is a small file in the state folder, so the command needs no token and works while
the web page is unreachable; the service reads it on every pass.  The service also records the
commit it runs (``running.json``), so a deployment can tell whether it runs old code.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import content, events

if TYPE_CHECKING:
    from .config import Config
    from .coordinator import Coordinator

__all__ = ["RESTART_STATUS", "MODES", "apply", "request", "resume", "drain_mode", "drain_request", "record_running",
           "running", "code_sha", "work_in_progress", "status"]

RESTART_STATUS = 75          # EX_TEMPFAIL: a failure to systemd, so Restart=on-failure starts it again
MODES = ("restart", "pause")
CODE_ROOT = Path(__file__).resolve().parents[2]


def _drain_file(config: "Config") -> Path:
    return config.paths.state_root / "drain.json"


def _running_file(config: "Config") -> Path:
    return config.paths.state_root / "running.json"


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, path)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def request(config: "Config", mode: str, by: str) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    data = {"mode": mode, "since": datetime.now(timezone.utc).isoformat(), "by": by}
    earlier = _read(_drain_file(config)) or {}
    if mode == "restart" and "pause" in (earlier.get("mode"), earlier.get("then")):
        data["then"] = "pause"
    _write(_drain_file(config), data)
    return data


def _restarted(config: "Config") -> None:
    """A restart request is fulfilled: cleared, or back to the pause it was asked during."""
    if (_read(_drain_file(config)) or {}).get("then") == "pause":
        request(config, "pause", by="restart")
    else:
        resume(config)


def resume(config: "Config") -> bool:
    """Clear a drain or pause; True when there was one."""
    try:
        _drain_file(config).unlink()
    except FileNotFoundError:
        return False
    return True


def lift_pause(config: "Config") -> bool:
    """The owner's resume: end a pause; True when there was one.  A restart waiting to happen is
    kept, so the code already checked out still loads (owner, 24 Nov 2026: the restart wins); a
    restart asked during a pause only loses the pause it would have returned to.  Resume used to
    delete the request whatever it held, so a resume while a restart waited cancelled it and the
    service went on with the old code."""
    data = _read(_drain_file(config)) or {}
    if data.get("mode") == "restart":
        if data.get("then") != "pause":
            return False
        data.pop("then")
        _write(_drain_file(config), data)
        return True
    return resume(config)


def drain_request(config: "Config") -> dict[str, Any] | None:
    """The drain or pause in force, {"mode", "since", "by", "then"}, or None."""
    data = _read(_drain_file(config)) or {}
    if data.get("mode") not in MODES:
        return None
    return {k: data.get(k) for k in ("mode", "since", "by", "then")}


def drain_mode(config: "Config") -> str | None:
    """"restart", "pause", or None when the service works normally."""
    data = _read(_drain_file(config)) or {}
    mode = data.get("mode")
    return mode if mode in MODES else None


def code_sha(root: Path = CODE_ROOT) -> str:
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def record_running(config: "Config") -> dict[str, Any]:
    """At start: which commit this service runs; a restart request is now fulfilled."""
    if drain_mode(config) == "restart":
        _restarted(config)
    data = {"sha": code_sha(), "pid": os.getpid(), "started_utc": datetime.now(timezone.utc).isoformat()}
    _write(_running_file(config), data)
    # content files committed for newer code wait for the restart onto it
    content.pin_code(data["sha"], code_sha)
    for shipped in sorted((Path(__file__).parent / "data").glob("*.toml")):
        content.load_toml(shipped)   # read now, while the checkout is the running commit
    return data


def running(config: "Config") -> dict[str, Any] | None:
    return _read(_running_file(config))


def work_in_progress(coordinator: "Coordinator", loop: Any) -> dict[str, int]:
    """Jobs running on the machines, routine steps under way in this service, and owner messages
    the Chief of Staff is still answering."""
    from .web import chief_front   # the web layer imports this module
    with coordinator._lock:
        jobs = coordinator.db.execute("SELECT COUNT(*) FROM jobs WHERE state = 'RUNNING'").fetchone()[0]
    steps = loop.steps_to_finish() if loop is not None else 0
    return {"jobs": int(jobs), "steps": steps, "replies": chief_front.replies_in_progress(coordinator)}


def ready_to_restart(coordinator: "Coordinator", loop: Any) -> bool:
    """A restart was asked and no step or Chief of Staff reply in this service runs any more:
    record it and say so.  Running jobs do not count: they outlive the restart and are collected
    after it."""
    if drain_mode(coordinator.config) != "restart":
        return False
    work = work_in_progress(coordinator, loop)
    if work["steps"] or work["replies"]:
        return False
    _restarted(coordinator.config)
    with coordinator._lock:
        events.record(coordinator.db, "service_restart", sha=(running(coordinator.config) or {}).get("sha", ""))
        coordinator.db.commit()
    return True


def apply(coordinator: "Coordinator", action: str, mode: str | None, by: str) -> bool:
    """"drain" (with mode "restart" or "pause") or "resume"; recorded as an event.  False when a
    resume finds nothing drained or paused."""
    if action == "drain":
        request(coordinator.config, mode or "", by=by)
        kind, detail = "service_drain", {"mode": mode, "by": by}
    elif action == "resume":
        if not lift_pause(coordinator.config):
            return False
        kind, detail = "service_resumed", {"by": by}
    else:
        raise ValueError("action must be drain or resume")
    with coordinator._lock:
        events.record(coordinator.db, kind, **detail)
        coordinator.db.commit()
    return True


def status(coordinator: "Coordinator", loop: Any = None) -> dict[str, Any]:
    config = coordinator.config
    data = _read(_drain_file(config)) or {}
    current = running(config) or {}
    checkout = code_sha()
    return {
        "drain": data.get("mode"), "drain_since": data.get("since"), "drain_by": data.get("by"),
        "running_sha": current.get("sha", ""), "checkout_sha": checkout,
        "new_code": bool(current.get("sha") and checkout and current.get("sha") != checkout),
        "work": work_in_progress(coordinator, loop),
    }
