"""Ends what a job started: marked processes and the containers it left behind.

An agent may start helpers in a new session (``setsid``, ``start_new_session``); they
leave the worker's process group and survive the agent.  Every process the agent starts
inherits the job marker in its environment, so the worker finds them by that marker,
not by their parent.  Containers are found by when they started and by the job's folder
they mount.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

__all__ = ["MARKER", "process_birth", "marked_process_evidence", "marked_processes", "stop_marked", "running_containers", "remove_job_containers",
           "remove_orphaned_worktree"]

MARKER = "TESSALLITE_BOT_JOB"


def process_birth(pid: int) -> dict:
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return {"pid": pid, "start": stat[19],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}


def marked_process_evidence(token: str, *, marker: str = MARKER, strict: bool = False,
                            candidates: tuple[dict, ...] = ()) -> list[dict]:
    """Capture birth before reading the marker, then exclude recycled PIDs."""
    needle = f"{marker}={token}".encode()
    own = os.getpid()
    found: list[dict] = []
    owned = {birth["pid"]: birth for birth in candidates}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == own:
            continue
        try:
            if entry.stat().st_uid != os.geteuid():
                continue
            birth = process_birth(int(entry.name))
            state = (entry / "stat").read_text().rsplit(")", 1)[1].split()[0]
            if state == "Z":
                continue
            environ = (entry / "environ").read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError:
            # An unreadable unrelated environment says nothing about this job.
            # The caller establishes ancestry/session/cached membership first.
            if strict and int(entry.name) in owned and process_birth(int(entry.name)) == owned[int(entry.name)]:
                raise
            continue   # another user's process, or already gone
        if needle in environ.split(b"\0"):
            try:
                if process_birth(int(entry.name)) == birth:
                    found.append(birth)
            except (FileNotFoundError, ProcessLookupError):
                continue
    return found


def marked_processes(token: str) -> list[int]:
    """Processes of this user whose environment carries ``MARKER=token``."""
    return [birth["pid"] for birth in marked_process_evidence(token)]


def _describe(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")[:200]
    except OSError:
        return ""


def stop_marked(token: str, grace_seconds: float) -> list[dict[str, Any]]:
    """TERM every marked process, KILL what is still there after the grace period."""
    pids = marked_processes(token)
    stopped = [{"pid": pid, "cmd": _describe(pid)} for pid in pids]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + max(grace_seconds, 0.0)
    while time.monotonic() < deadline and marked_processes(token):
        time.sleep(0.5)
    for pid in marked_processes(token):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return stopped


def _docker(*args: str) -> tuple[int, str]:
    try:
        completed = subprocess.run(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)
    return completed.returncode, completed.stdout.decode("utf-8", "replace")


def running_containers() -> set[str] | None:
    """Ids of the running containers; None when Docker cannot be asked."""
    code, out = _docker("ps", "-q", "--no-trunc")
    if code != 0:
        return None
    return {line.strip() for line in out.splitlines() if line.strip()}


def _within(path: str, roots: list[Path]) -> bool:
    try:
        resolved = Path(path).resolve()
    except OSError:
        return False
    return any(resolved == root or root in resolved.parents for root in roots)


def remove_job_containers(before: set[str] | None, roots: list[str]) -> dict[str, Any]:
    """Remove containers that started during the job and mount one of ``roots``.

    A container that was already running, or that mounts nothing of this job, belongs to
    someone else and is left alone.
    """
    if before is None:
        return {"removed": [], "error": "docker was not available when the job started"}
    after = running_containers()
    if after is None:
        return {"removed": [], "error": "docker could not be asked after the job"}
    new = sorted(after - before)
    if not new:
        return {"removed": []}
    code, out = _docker("inspect", *new)
    if code != 0:
        return {"removed": [], "error": out.strip()[-500:]}
    resolved_roots = [Path(r).resolve() for r in roots if r]
    removed: list[dict[str, str]] = []
    errors: list[str] = []
    for info in json.loads(out):
        sources = [m.get("Source", "") for m in info.get("Mounts") or []]
        if not any(_within(s, resolved_roots) for s in sources):
            continue
        name = str(info.get("Name", "")).lstrip("/")
        code, rm_out = _docker("rm", "-f", info["Id"])
        if code == 0:
            removed.append({"id": info["Id"][:12], "name": name})
        else:
            errors.append(f"{name}: {rm_out.strip()[-200:]}")
    report: dict[str, Any] = {"removed": removed}
    if errors:
        report["error"] = "; ".join(errors)
    return report


def remove_orphaned_worktree(path: str, image: str) -> dict[str, Any]:
    """Remove a worktree folder git has already let go of, files owned by root included.

    Only an orphan is touched: its ``.git`` file points at worktree metadata that no longer
    exists, so git holds nothing of it and it can carry no commit.  A worktree git still knows
    (for example one kept for its uncommitted changes) is never removed here.
    """
    folder = Path(path)
    if not folder.exists():
        return {"removed": True}
    marker = folder / ".git"
    try:
        gitdir = marker.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip() if marker.is_file() else ""
    except OSError:
        gitdir = ""
    if not gitdir or Path(gitdir).exists():
        return {"removed": False, "error": "git still knows this worktree; left as it is"}
    if not image:
        return {"removed": False, "error": "files owned by another user remain; set [worker] leftover_cleanup_image"}
    code, out = _docker("run", "--rm", "--network", "none", "-v", f"{folder.parent}:/leftover",
                        image, "rm", "-rf", f"/leftover/{folder.name}")
    return {"removed": code == 0 and not folder.exists(), **({"error": out[-300:]} if code else {})}
