"""Carries a failed writing job's unfinished work to the next attempt.

The saved form is a binary-safe patch from the job's start commit to everything in its
worktree at the end (local commits, edits and new files; ignored files are left out).
A patch travels with the result, so the next attempt may run on any machine, on any harness;
it is applied uncommitted.  When the branch moved on between the attempts it is merged onto the
new commit three ways, and a conflict stays marked in its file for the agent to settle, so a
change of harness or machine never drops the earlier work (15 Dec 2026: seven attempts' work,
up to 36 files, was dropped because the branch had moved).
"""
from __future__ import annotations

import base64
import binascii
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

__all__ = ["tree_snapshot", "save_wip", "apply_resume", "PATCH_NAME"]

PATCH_NAME = "wip.patch"


def _git(repo: str, *args: str, env: dict[str, str] | None = None) -> tuple[int, bytes]:
    completed = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, env=env, check=False)
    return completed.returncode, completed.stdout


def tree_snapshot(workdir: str, index_file: Path) -> str | None:
    """A tree id for every file in the working tree (tracked and untracked).

    Built in a private index file, so the checkout's own index is untouched.
    Files covered by .gitignore are not part of it.
    """
    env = dict(os.environ, GIT_INDEX_FILE=str(index_file))
    out = b""
    for args in (["read-tree", "HEAD"], ["add", "-A"], ["write-tree"]):
        code, out = _git(workdir, *args, env=env)
        if code != 0:
            return None
    return out.decode("utf-8", "replace").strip() or None


def _as_seeded(workdir: str, name: str, seeded: dict[str, str]) -> bool:
    """The file still holds exactly what the worker seeded into it (not the job's work)."""
    if name not in seeded:
        return False
    try:
        return (Path(workdir) / name).read_text(encoding="utf-8") == seeded[name]
    except (OSError, UnicodeDecodeError):
        return False


def save_wip(workdir: str, start_sha: str | None, job_dir: Path, max_bytes: int,
             seeded: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Write ``wip.patch`` into the job folder; None when there is nothing to keep.

    A file the worker seeded (``seeded``: path -> text, the owner's decisions file) is the job's
    work only once the job changed it: an attempt refused before it did anything keeps nothing,
    so the run goes on carrying the work an earlier attempt saved instead of replacing it."""
    if not start_sha:
        return None
    index_file = job_dir / "wip.index"
    try:
        tree = tree_snapshot(workdir, index_file)
    finally:
        index_file.unlink(missing_ok=True)
    if not tree:
        return {"error": "the worktree could not be read"}
    code, names = _git(workdir, "diff", "--name-only", start_sha, tree)
    files = [n for n in names.decode("utf-8", "replace").splitlines() if n.strip()] if code == 0 else []
    left_out = [n for n in files if _as_seeded(workdir, n, seeded or {})]
    files = [n for n in files if n not in left_out]
    if not files:
        return None
    spec = ["--", ".", *(f":(exclude,literal){n}" for n in left_out)] if left_out else []
    code, patch = _git(workdir, "diff", "--binary", "--full-index", start_sha, tree, *spec)
    if code != 0:
        return {"error": patch.decode("utf-8", "replace")[-500:], "files": files}
    if len(patch) > max_bytes:
        return {"error": f"the unfinished work is {len(patch)} bytes; the limit is {max_bytes}",
                "files": files, "bytes": len(patch)}
    (job_dir / PATCH_NAME).write_bytes(patch)
    return {"base_sha": start_sha, "patch": PATCH_NAME, "files": files, "bytes": len(patch)}


def _unmerged(workdir: str) -> list[str]:
    code, out = _git(workdir, "diff", "--name-only", "--diff-filter=U")
    return [n for n in out.decode("utf-8", "replace").splitlines() if n.strip()] if code == 0 else []


def apply_resume(workdir: str, start_sha: str | None, resume: dict[str, Any], job_dir: Path,
                 keep_dir: str | None = None) -> dict[str, Any]:
    """Apply an earlier attempt's patch, uncommitted, in a worktree nothing else has touched yet;
    report what happened.

    On the commit the earlier work started from, or wherever it still applies as it is, it is
    applied as it is.  On a newer commit it is merged three ways: what merges is applied, and a
    conflict is left marked and unmerged in its file (``conflicts``), so git refuses a commit
    until the agent settles it.  The patch itself is also left in ``keep_dir`` (the job's
    scratch folder) as ``earlier-work.patch``, for the agent to read whatever happened."""
    base = str(resume.get("base_sha") or "")
    report: dict[str, Any] = {"from_plan": resume.get("from_plan"), "base_sha": base, "applied": False}
    try:
        patch = base64.b64decode(str(resume.get("patch_b64") or ""), validate=True)
    except (binascii.Error, ValueError):
        report["reason"] = "the earlier work arrived damaged"
        return report
    patch_file = job_dir / "resume.patch"
    patch_file.write_bytes(patch)
    if keep_dir:
        kept = Path(keep_dir) / "earlier-work.patch"
        shutil.copyfile(patch_file, kept)
        report["patch"] = str(kept)
    if not start_sha:
        report["reason"] = "the commit this attempt starts from is unknown"
        return report
    files = list(resume.get("files") or [])
    code, out = _git(workdir, "apply", "--check", "--binary", str(patch_file))
    if code == 0:
        code, out = _git(workdir, "apply", "--binary", str(patch_file))
        if code == 0:
            report.update(applied=True, files=files)
            return report
    elif start_sha != base:
        # the branch moved on since: merged onto it from the blobs the patch names (--full-index)
        code, out = _git(workdir, "apply", "--3way", "--binary", str(patch_file))
        conflicts = _unmerged(workdir)
        if conflicts:
            report.update(applied=True, files=files, conflicts=conflicts, onto=start_sha)
            return report
        if code == 0:
            _git(workdir, "reset", "--quiet")   # unstaged, as a plain apply leaves it
            if not _git(workdir, "status", "--porcelain")[1].strip():
                report["reason"] = "the branch already holds this work"
                return report
            report.update(applied=True, files=files, onto=start_sha)
            return report
        # nothing half-applied is left behind: the worktree is as the branch has it
        _git(workdir, "reset", "--quiet", "--hard")
        _git(workdir, "clean", "-fdq")
    report["reason"] = out.decode("utf-8", "replace").strip()[-500:]
    return report
