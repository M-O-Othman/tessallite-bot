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

__all__ = ["MARKER", "marked_processes", "stop_marked", "running_containers", "remove_job_containers",
           "remove_left_worktree", "remove_scratch", "sweep_kept_worktrees"]

MARKER = "TESSALLITE_BOT_JOB"
SCRATCH = "scratch"   # the folder, next to the job worktrees, that holds each job's scratch folder


def marked_processes(token: str) -> list[int]:
    """Processes of this user whose environment carries ``MARKER=token``."""
    needle = f"{MARKER}={token}".encode()
    own = os.getpid()
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == own:
            continue
        try:
            environ = (entry / "environ").read_bytes()
        except OSError:
            continue   # another user's process, or already gone
        if needle in environ.split(b"\0"):
            found.append(int(entry.name))
    return found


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


def remove_left_worktree(repo: str, path: str, image: str, *, released: bool = False) -> dict[str, Any]:
    """Remove what is left of a job's worktree, files owned by root included, then git's record.

    Removed only when it can carry no work: git has let go of it (its ``.git`` file points at
    worktree metadata that no longer exists), or ``released``: git accepted removing it (its own
    checks for changes passed, or the work was saved first) and only files it could not delete
    stopped it.  When git refuses to delete a folder it keeps its record, so a worktree stopped
    by a test container's root-owned files is never an orphan by itself.
    """
    folder = Path(path)
    if folder.exists():
        marker = folder / ".git"
        try:
            gitdir = marker.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip() if marker.is_file() else ""
        except OSError:
            gitdir = ""
        if not released and (not gitdir or Path(gitdir).exists()):
            return {"removed": False, "error": "git still knows this worktree; left as it is"}
        if not image:
            return {"removed": False, "error": "files owned by another user remain; set [worker] leftover_cleanup_image"}
        code, out = _docker("run", "--rm", "--network", "none", "-v", f"{folder.parent}:/leftover",
                            image, "rm", "-rf", f"/leftover/{folder.name}")
        if code != 0 or folder.exists():
            return {"removed": False, "error": out[-300:] or "the folder is still there"}
    subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True, text=True, check=False)
    return {"removed": True}


def _newest(folder: Path, limit: int = 2000) -> float:
    """The latest modification time among a folder's first entries (a job still writing is recent)."""
    newest = folder.lstat().st_mtime
    if folder.is_dir():
        try:
            for count, item in enumerate(folder.rglob("*")):
                if count >= limit:
                    break
                newest = max(newest, item.lstat().st_mtime)
        except OSError:
            pass   # a folder a container made unreadable: what was read so far decides
    return newest


def remove_scratch(path: str, image: str) -> dict[str, Any]:
    """Remove a job's scratch folder, files a test container wrote as root included."""
    import shutil
    folder = Path(path)
    if not folder.exists():
        return {"removed": True}
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists() and image:
        _docker("run", "--rm", "--network", "none", "-v", f"{folder.parent}:/leftover",
                image, "rm", "-rf", f"/leftover/{folder.name}")
    if folder.exists():
        return {"removed": False, "error": "files owned by another user remain"
                + ("" if image else "; set [worker] leftover_cleanup_image")}
    return {"removed": True}


def sweep_kept_worktrees(repo: str, space: str, jobs_root: str, hours: float, image: str,
                         current: str) -> list[str]:
    """Remove job worktrees in ``space`` kept longer than ``hours`` (a failed job whose work could not
    be saved, or one left by a crash), so kept folders cannot fill the disk; the names removed.

    The age is from the job's result (when the job ended), else from the folder.  ``current``, the
    folder of the job about to run, is never touched; a job runs at most its harness's timeout,
    far less than the retention, so a running job's folder is never old enough.
    """
    if hours <= 0 or not Path(space).is_dir():
        return []
    limit = time.time() - hours * 3600
    removed = []
    # scratch folders: a job's own goes when it ends; what is older than the retention is left over
    # (a crash, or the Bot-wide scratch folder of earlier versions)
    for entry in sorted((Path(space) / SCRATCH).glob("*")):
        try:
            if _newest(entry) > limit:
                continue
            if entry.is_dir():
                gone = remove_scratch(str(entry), image)["removed"]
            else:
                entry.unlink()
                gone = True
        except OSError:
            continue
        if gone:
            removed.append(f"{SCRATCH}/{entry.name}")
    for folder in sorted(Path(space).glob("P-*_*")):
        if str(folder) == current or not folder.is_dir():
            continue
        plan, _, job = folder.name.rpartition("_")
        result = Path(jobs_root) / plan / job / "result.json"
        try:
            ended = result.stat().st_mtime if result.is_file() else folder.stat().st_mtime
        except OSError:
            continue
        if ended > limit:
            continue
        done = subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", str(folder)],
                              capture_output=True, text=True, check=False)
        if done.returncode == 0 or remove_left_worktree(repo, str(folder), image, released=True)["removed"]:
            removed.append(folder.name)
    return removed
