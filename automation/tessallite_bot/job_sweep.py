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
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

__all__ = ["MARKER", "marked_processes", "stop_marked", "running_containers", "remove_job_containers",
           "remove_left_worktree", "remove_scratch", "sweep_kept_worktrees", "newest_change",
           "plan_folders", "plan_prefix", "sweep_old_folders"]

MARKER = "TESSALLITE_BOT_JOB"
SCRATCH = "scratch"   # the folder, next to the job worktrees, that holds each job's scratch folder
RETENTION_STAMP = ".folder-retention"   # in a swept folder: when its last retention pass ran
DAY = 86400.0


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


def newest_change(folder: Path, limit: int = 2000) -> float:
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
            if newest_change(entry) > limit:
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


PLAN_ID_SHAPE = r"-\d{8}-\d{3,}"   # after the prefix, in the plan ids the controller gives (<prefix>-YYYYMMDD-NNN)


def plan_folders(prefix: str) -> "re.Pattern[str]":
    """The names of plans' folders (their plan ids) with this prefix."""
    return re.compile(re.escape(prefix) + PLAN_ID_SHAPE)


def plan_prefix(name: str) -> str | None:
    """The prefix of a plan id, None when ``name`` is no plan id."""
    found = re.fullmatch("(.+)" + PLAN_ID_SHAPE, name)
    return found.group(1) if found else None


def sweep_old_folders(root: str | Path, days: float, names: "re.Pattern[str]",
                      keep: "set[str] | frozenset[str]" = frozenset(), now: float | None = None) -> list[str] | None:
    """Remove the folders in ``root`` named in full by ``names`` in which nothing changed for
    ``days`` days, so finished plans' and jobs' folders cannot fill the disk (owner, 21 Dec 2026:
    keep 7 days); the names removed, or None when no pass was due.  At most one pass a day: a stamp
    in ``root`` records the last one and what it removed.  ``keep`` names folders that stay whatever
    their age; ``days`` 0 keeps everything."""
    folder_root = Path(root)
    if days <= 0 or not folder_root.is_dir():
        return None
    now = time.time() if now is None else now
    stamp = folder_root / RETENTION_STAMP
    try:
        if stamp.is_file() and stamp.stat().st_mtime > now - DAY:
            return None
        entries = sorted(folder_root.iterdir())
    except OSError:
        return None
    import shutil
    limit = now - days * DAY
    removed = []
    for folder in entries:
        try:
            if (not names.fullmatch(folder.name) or folder.name in keep or folder.is_symlink()
                    or not folder.is_dir()):
                continue
            # every entry is read: a folder is old only when nothing in it is recent
            if newest_change(folder, limit=10**9) > limit:
                continue
        except OSError:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            removed.append(folder.name)
    try:
        stamp.write_text(f"{len(removed)} folders unchanged for {days:g} days removed\n", encoding="utf-8")
        os.utime(stamp, (now, now))
    except OSError:
        pass   # the pass is tried again at the next chance
    return removed
