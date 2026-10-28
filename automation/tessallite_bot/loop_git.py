"""Git facts and the integration merge, done by software on the controller's own checkout.

The loop driver never asks an AI to merge or to decide which commit was reviewed:
it reads exact SHAs from the remote, builds the review diff, and merges the exact
reviewed SHA without force.  Every function fails closed with a ConfigError.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .branches import is_protected, protected_set, sanitize_ref
from .config import Config
from .models import ConfigError

__all__ = ["local_checkout", "fetch", "remote_sha", "is_ancestor", "review_base", "review_diff", "merge_into", "copy_branch", "prune_merge_worktrees"]


def _git(repo: str, *args: str) -> tuple[int, str]:
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    return done.returncode, (done.stdout + done.stderr).strip()


def _must(repo: str, *args: str) -> str:
    code, out = _git(repo, *args)
    if code != 0:
        raise ConfigError(f"git {' '.join(args[:3])} failed: {out[-400:]}")
    return out


def local_checkout(config: Config, project: str) -> str:
    """The controller works only on a local, enabled machine's checkout of the project."""
    config.repository(project)
    for machine in config.machines.values():
        path = config.checkout(machine, project) if machine.local and machine.enabled else None
        if path and Path(path).expanduser().is_dir():
            return str(Path(path).expanduser())
    raise ConfigError(f"no enabled local machine has a checkout of project {project!r}")


def fetch(repo: str) -> None:
    _must(repo, "fetch", "--prune", "origin")


def remote_sha(repo: str, branch: str) -> str | None:
    code, out = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")
    return out if code == 0 and len(out) == 40 else None


def is_ancestor(repo: str, older: str, newer: str) -> bool:
    return _git(repo, "merge-base", "--is-ancestor", older, newer)[0] == 0


def review_base(repo: str, base_branch: str, head_sha: str, *, also: str | None = None,
                since: str | None = None) -> str:
    """The commit a branch's change is measured from.

    ``since`` (a reviewed or trusted point of this same branch, used for the integration
    branch) wins when it is an ancestor of the head.  Otherwise the base is the latest fork
    point from the base branch and, when given, from ``also`` (the routine's integration
    branch): a group branch that took the integration branch in is measured from there, so
    its review covers its own work, not everything already integrated.
    """
    if since and since != head_sha and is_ancestor(repo, since, head_sha):
        return since
    forks = []
    for branch in filter(None, (base_branch, also)):
        ref = remote_sha(repo, branch)
        if ref is None:
            if branch == base_branch:
                raise ConfigError(f"base branch origin/{base_branch} does not exist")
            continue
        forks.append(_must(repo, "merge-base", ref, head_sha))
    base_sha = forks[0]
    for fork in forks[1:]:
        if fork != base_sha and is_ancestor(repo, base_sha, fork):
            base_sha = fork   # the later fork point
    if base_sha == head_sha:
        raise ConfigError(f"commit {head_sha[:12]} adds nothing relative to {base_branch}"
                          + (f" or {also}" if also else ""))
    return base_sha


def review_diff(repo: str, base_branch: str, head_sha: str, limit: int, *, also: str | None = None,
                since: str | None = None) -> tuple[str, str]:
    """The change a branch brings, measured from ``review_base``: (base_sha, diff)."""
    base_sha = review_base(repo, base_branch, head_sha, also=also, since=since)
    diff = _must(repo, "diff", "--no-color", f"{base_sha}..{head_sha}")
    if not diff.strip():
        raise ConfigError(f"commit {head_sha[:12]} adds nothing relative to {base_branch}")
    if len(diff) > limit:
        raise ConfigError(
            f"the change is {len(diff)} characters, more than the review limit of {limit}; "
            "split the branch or raise max_diff_chars"
        )
    return base_sha, diff


def merge_into(
    config: Config, project: str, repo: str, work_dir: Path,
    *, source_branch: str, source_sha: str, target: str, message: str,
    expected_target: str | None = None,
) -> dict[str, str | bool]:
    """Merge exactly ``source_sha`` into ``target`` and push without force.

    ``target`` is created from the project's base branch when it does not exist
    yet.  The source branch must still point at the reviewed SHA: a push after
    the review means the merge would include unreviewed commits.
    """
    repository = config.repository(project)
    protected = protected_set(repository.protected_branches, config.worker.protected_branches)
    if is_protected(target, protected):
        raise ConfigError(f"integration branch {target!r} is protected in project {project!r}")
    fetch(repo)
    current = remote_sha(repo, source_branch)
    if current != source_sha:
        raise ConfigError(
            f"branch {source_branch} moved after its review ({source_sha[:12]} reviewed, "
            f"{(current or 'missing')[:12]} now); refusing to merge unreviewed commits"
        )
    existing = remote_sha(repo, target)
    # Empty means admission observed no target; None is an explicitly ungated merge.
    if expected_target is not None and (existing or "") != expected_target:
        raise ConfigError(f"integration target {target} changed since it was trusted; review it before merging")
    start = existing or remote_sha(repo, repository.base_branch)
    if start is None:
        raise ConfigError(f"neither origin/{target} nor origin/{repository.base_branch} exists")
    work_dir.parent.mkdir(parents=True, exist_ok=True)
    _must(repo, "worktree", "add", "--detach", str(work_dir), start)
    try:
        code, out = _git(str(work_dir), "merge", "--no-ff", "--no-edit", "-m", message, source_sha)
        if code != 0:
            _git(str(work_dir), "merge", "--abort")
            raise ConfigError(f"merge of {source_branch} into {target} has conflicts: {out[-400:]}")
        merged = _must(str(work_dir), "rev-parse", "HEAD")
        # Prove fast-forward locally, then compare-and-swap the exact remote
        # value atomically. An ordinary push permits recreating a deleted ref
        # or restoring history removed by a rewind during the merge.
        if existing and not is_ancestor(str(work_dir), existing, merged):
            raise ConfigError(f"integration update of {target} is not a fast-forward")
        code, out = _git(str(work_dir), "push", f"--force-with-lease=refs/heads/{target}:{existing or ''}",
                         "origin", f"HEAD:refs/heads/{target}")
        if code != 0:
            refreshed, _ = _git(repo, "fetch", "--prune", "origin")
            if refreshed == 0 and remote_sha(repo, target) != existing:
                raise ConfigError(f"integration target {target} changed during the merge: {out[-400:]}")
            raise ConfigError(f"git push of integration target {target} failed: {out[-400:]}")
    finally:
        _git(repo, "worktree", "remove", str(work_dir))
    return {"target": target, "merged_sha": merged, "created": existing is None,
            "source_sha": source_sha, "start_sha": start, "review_base": expected_target or start}


def copy_branch(config: Config, project: str, source: str, target: str) -> dict[str, str]:
    """Create ``target`` on origin as an exact copy of ``source``; never overwrites a branch.

    Used when the owner asks the Chief of Staff to prepare a working branch for a
    routine (for example a copy of the project's working line for a benchmark run).
    """
    repository = config.repository(project)
    if sanitize_ref(target) != target:
        raise ConfigError(f"{target!r} is not a valid branch name")
    protected = protected_set(repository.protected_branches, config.worker.protected_branches)
    if is_protected(target, protected):
        raise ConfigError(f"branch {target!r} is protected in project {project!r}")
    repo = local_checkout(config, project)
    fetch(repo)
    if remote_sha(repo, target) is not None:
        raise ConfigError(f"branch {target!r} already exists; choose another name")
    sha = remote_sha(repo, source)
    if sha is None:
        raise ConfigError(f"branch {source!r} is not on origin")
    _must(repo, "push", "origin", f"{sha}:refs/heads/{target}")
    return {"branch": target, "source": source, "sha": sha}


def prune_merge_worktrees(config: Config) -> None:
    """Remove merge worktrees a crash left behind, on every local checkout."""
    import shutil
    folder = config.paths.local_work_dir / "merges"
    for project in config.repositories:
        try:
            repo = local_checkout(config, project)
        except ConfigError:
            continue
        _git(repo, "worktree", "prune")
    if folder.is_dir():
        for leftover in folder.iterdir():
            shutil.rmtree(leftover, ignore_errors=True)
