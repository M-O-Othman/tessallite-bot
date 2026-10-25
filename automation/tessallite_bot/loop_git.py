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

__all__ = ["local_checkout", "fetch", "remote_sha", "review_base", "review_diff", "merge_into", "copy_branch"]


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


def review_base(repo: str, base_branch: str, head_sha: str) -> str:
    """The commit a branch's change is measured from: its fork point from the base branch."""
    base_ref = remote_sha(repo, base_branch)
    if base_ref is None:
        raise ConfigError(f"base branch origin/{base_branch} does not exist")
    base_sha = _must(repo, "merge-base", base_ref, head_sha)
    if base_sha == head_sha:
        raise ConfigError(f"commit {head_sha[:12]} adds nothing relative to {base_branch}")
    return base_sha


def review_diff(repo: str, base_branch: str, head_sha: str, limit: int) -> tuple[str, str]:
    """The change a branch brings relative to the project's base branch: (base_sha, diff)."""
    base_sha = review_base(repo, base_branch, head_sha)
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
        _must(str(work_dir), "push", "origin", f"HEAD:refs/heads/{target}")
    finally:
        _git(repo, "worktree", "remove", str(work_dir))
    return {"target": target, "merged_sha": merged, "created": existing is None,
            "source_sha": source_sha, "start_sha": start}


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
