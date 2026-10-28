"""Carries a failed writing job's unfinished work to the next attempt.

The saved form is a binary-safe patch from the job's original base commit to everything in its
worktree at the end (local commits, edits and new files; ignored files are left out).
A patch travels with the result, so the next attempt may run on any machine; it is
applied uncommitted, and only on that base (or on the inherited tip using the head patch).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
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


def save_wip(workdir: str, start_sha: str | None, job_dir: Path, max_bytes: int) -> dict[str, Any] | None:
    """Write ``wip.patch`` into the job folder; None when there is nothing to keep."""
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
    code, head = _git(workdir, "rev-parse", "HEAD")
    head_sha = head.decode().strip() if code == 0 else start_sha
    if not files and head_sha == start_sha:
        return None
    code, patch = _git(workdir, "diff", "--binary", "--full-index", start_sha, tree)
    if code != 0:
        return {"error": patch.decode("utf-8", "replace")[-500:], "files": files}
    if len(patch) > max_bytes:
        return {"error": f"the unfinished work is {len(patch)} bytes; the limit is {max_bytes}",
                "files": files, "bytes": len(patch)}
    (job_dir / PATCH_NAME).write_bytes(patch)
    saved = {"base_sha": start_sha, "patch": PATCH_NAME, "files": files, "bytes": len(patch),
             "sha256": hashlib.sha256(patch).hexdigest()}
    # A same-job dynamic branch retry keeps local commits on its branch. Carry only
    # edits beyond that tip; a new job still receives the complete patch above.
    if head_sha != start_sha:
        code, edits = _git(workdir, "diff", "--binary", "--full-index", head_sha, tree)
        if code == 0 and len(edits) <= max_bytes:
            (job_dir / "wip-head.patch").write_bytes(edits)
            saved["head"] = {"base_sha": head_sha, "patch": "wip-head.patch", "bytes": len(edits),
                             "sha256": hashlib.sha256(edits).hexdigest(), "files": files}
    return saved


def apply_resume(workdir: str, start_sha: str | None, resume: dict[str, Any], job_dir: Path) -> dict[str, Any]:
    """Apply an earlier attempt's patch, uncommitted; report what happened."""
    base = str(resume.get("base_sha") or "")
    report: dict[str, Any] = {"from_plan": resume.get("from_plan"), "base_sha": base, "applied": False}
    if not start_sha or start_sha != base:
        report["reason"] = f"the branch is at {str(start_sha)[:12]}, the earlier work started at {base[:12]}"
        return report
    try:
        patch = base64.b64decode(str(resume.get("patch_b64") or ""), validate=True)
    except (binascii.Error, ValueError):
        report["reason"] = "the earlier work arrived damaged"
        return report
    if resume.get("sha256") and hashlib.sha256(patch).hexdigest() != resume["sha256"]:
        report["reason"] = "the earlier work arrived damaged"
        return report
    if not patch and resume.get("bytes") == 0:
        report["applied"] = True
        report["files"] = []
        return report
    patch_file = job_dir / "resume.patch"
    patch_file.write_bytes(patch)
    for args in (["apply", "--check", "--binary", str(patch_file)], ["apply", "--binary", str(patch_file)]):
        code, out = _git(workdir, *args)
        if code != 0:
            report["reason"] = out.decode("utf-8", "replace").strip()[-500:]
            return report
    report["applied"] = True
    report["files"] = list(resume.get("files") or [])
    return report
