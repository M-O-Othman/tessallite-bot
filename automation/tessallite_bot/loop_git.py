"""Git facts and the integration merge, on the controller's own checkout.

Software reads exact SHAs from the remote, builds the review diff, and prepares, checks,
commits and pushes the merge of the exact reviewed SHA, never with force.  The Chief of Staff
attends every merge in between (chief_merge.py).  Every function fails closed with a ConfigError.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .branches import is_protected, protected_set, sanitize_ref
from .config import Config
from .models import ConfigError

__all__ = ["BranchMoved", "local_checkout", "fetch", "remote_sha", "is_ancestor", "review_base", "review_diff", "OpenMerge",
           "open_merge", "take_side", "index_entries", "blob", "unstaged", "commit_and_push", "close_merge",
           "copy_branch", "delete_merged_branch", "prune_merge_worktrees"]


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


class BranchMoved(ConfigError):
    """The branch moved since the run recorded it (another lane pushed): merging it now would
    bring in work no step of the run has seen."""


@dataclass
class OpenMerge:
    """A merge into the integration branch, started in its own worktree and not committed.

    ``ours`` is the integration branch's tip (``start``); ``theirs`` the branch's reviewed commit.
    """
    work: Path
    target: str
    source_sha: str
    start: str
    created: bool
    conflicted: list[str]
    overlap: list[str]
    already_merged: bool = False


def open_merge(config: Config, project: str, repo: str, work_dir: Path,
               *, source_branch: str, source_sha: str, target: str) -> OpenMerge:
    """Start merging exactly ``source_sha`` into ``target`` in ``work_dir``, without committing.

    ``target`` is created from the project's base branch when it does not exist yet.  The
    source branch must still point at ``source_sha``, the state the run last recorded: a push
    since then (another lane) would bring in work the run has not seen.  ``close_merge`` must
    follow, whatever happens.
    """
    repository = config.repository(project)
    protected = protected_set(repository.protected_branches, config.worker.protected_branches)
    if is_protected(target, protected):
        raise ConfigError(f"integration branch {target!r} is protected in project {project!r}")
    fetch(repo)
    current = remote_sha(repo, source_branch)
    if current != source_sha:
        raise BranchMoved(
            f"branch {source_branch} moved since this run recorded it ({source_sha[:12]} recorded, "
            f"{(current or 'missing')[:12]} now); refusing to merge work the run has not seen"
        )
    existing = remote_sha(repo, target)
    start = existing or remote_sha(repo, repository.base_branch)
    if start is None:
        raise ConfigError(f"neither origin/{target} nor origin/{repository.base_branch} exists")
    work_dir.parent.mkdir(parents=True, exist_ok=True)
    _must(repo, "worktree", "add", "--detach", str(work_dir), start)
    opened = OpenMerge(work_dir, target, source_sha, start, existing is None, [], [])
    if is_ancestor(repo, source_sha, start):
        opened.already_merged = True   # nothing to merge: the integration branch has it already
        return opened
    _git(str(work_dir), "merge", "--no-ff", "--no-commit", source_sha)
    opened.conflicted = _names(_git(str(work_dir), "diff", "--name-only", "--diff-filter=U")[1])
    base = _must(str(work_dir), "merge-base", start, source_sha)
    both = set(_names(_must(str(work_dir), "diff", "--name-only", f"{base}..{start}")))
    opened.overlap = sorted(both & set(_names(_must(str(work_dir), "diff", "--name-only", f"{base}..{source_sha}")))
                            - set(opened.conflicted))
    return opened


def _names(text: str) -> list[str]:
    return sorted({line.strip() for line in text.splitlines() if line.strip()})


def take_side(merge: OpenMerge, path: str, side: str) -> None:
    """The owner's choice for one file: the integration branch's version or the branch's."""
    ref = merge.start if side == "integration" else merge.source_sha
    work = str(merge.work)
    if _git(work, "cat-file", "-e", f"{ref}:{path}")[0] == 0:
        _must(work, "checkout", ref, "--", path)
        _must(work, "add", "--", path)
    else:
        _must(work, "rm", "-f", "--ignore-unmatch", "--", path)   # that side deleted the file


def stage(merge: OpenMerge, path: str, *, removed: bool = False) -> None:
    """Stage one file of the merge as it is in the worktree, or as deleted."""
    if removed:
        _must(str(merge.work), "rm", "-f", "--ignore-unmatch", "--", path)
    else:
        _must(str(merge.work), "add", "--", path)


def index_entries(merge: OpenMerge) -> dict[str, tuple[str, str, str]]:
    """{path: (mode, blob, stage)} of the merge's index; an unmerged path keeps its highest stage."""
    entries: dict[str, tuple[str, str, str]] = {}
    for line in _must(str(merge.work), "ls-files", "-s").splitlines():
        meta, _, path = line.partition("\t")
        mode, blob, stage = meta.split()
        entries[path] = (mode, blob, stage)
    return entries


def blob(merge: OpenMerge, side: str, path: str) -> str | None:
    ref = merge.start if side == "integration" else merge.source_sha
    code, out = _git(str(merge.work), "rev-parse", "--verify", "--quiet", f"{ref}:{path}")
    return out if code == 0 else None


def unstaged(merge: OpenMerge) -> list[str]:
    """Tracked files changed in the worktree but not staged (left out of the commit)."""
    return _names(_must(str(merge.work), "diff", "--name-only"))


def commit_and_push(merge: OpenMerge, message: str) -> str:
    """Commit the attended merge, check its parents, and push it only onto the tip it started from."""
    work = str(merge.work)
    if merge.already_merged:
        return merge.start
    _must(work, "commit", "--no-edit", "-m", message)
    merged = _must(work, "rev-parse", "HEAD")
    parents = _must(work, "rev-list", "--parents", "-n", "1", merged).split()[1:]
    if parents != [merge.start, merge.source_sha]:
        raise ConfigError("the merge commit's parents are not the integration tip and the reviewed commit")
    # compare-and-swap on the exact tip the merge started from: a branch deleted, rewound or
    # moved during the merge is refused, never recreated or overwritten (ported from bot-integration)
    if not merge.created and not is_ancestor(work, merge.start, merged):
        raise ConfigError(f"the merge into {merge.target} is not a fast-forward of its tip")
    lease = "" if merge.created else merge.start
    code, out = _git(work, "push", f"--force-with-lease=refs/heads/{merge.target}:{lease}",
                     "origin", f"HEAD:refs/heads/{merge.target}")
    if code != 0:
        raise ConfigError(f"{merge.target} changed during the merge or refused the push: {out[-400:]}")
    return merged


def close_merge(repo: str, merge: OpenMerge | None, work_dir: Path) -> None:
    """Drop whatever was not committed and remove the worktree."""
    if merge is not None and not merge.already_merged:
        _git(str(work_dir), "merge", "--abort")
    _git(repo, "worktree", "remove", "--force", str(work_dir))


def delete_merged_branch(config: Config, project: str, repo: str, branch: str, sha: str,
                         target: str) -> dict[str, str | bool]:
    """Delete ``branch`` on origin once its merge is pushed (owner, 21 Nov 2026: the Chief of Staff
    deletes the merged branch when the merge is done).

    Only when every commit of it is on ``target`` and its tip is still the merged ``sha``: a
    branch that gained commits since is kept, and the delete is a compare-and-swap on that tip.
    A protected branch, and the integration branch itself, are never deleted.  Never raises: the
    merge stands either way, and the reason a branch was kept is returned.
    """
    repository = config.repository(project)
    protected = protected_set(repository.protected_branches, config.worker.protected_branches)
    if branch == target or is_protected(branch, protected):
        return {"deleted": False, "reason": f"{branch} is protected or the integration branch"}
    try:
        fetch(repo)
        tip, merged_into = remote_sha(repo, branch), remote_sha(repo, target)
    except ConfigError as exc:
        return {"deleted": False, "reason": str(exc)[:300]}
    if tip is None:
        return {"deleted": False, "reason": f"{branch} is no longer on origin"}
    if tip != sha:
        return {"deleted": False, "reason": f"{branch} has commits after the merged {sha[:12]}"}
    if merged_into is None or not is_ancestor(repo, sha, merged_into):
        return {"deleted": False, "reason": f"{target} does not contain {sha[:12]}"}
    code, out = _git(repo, "push", f"--force-with-lease=refs/heads/{branch}:{sha}", "origin",
                     f":refs/heads/{branch}")
    if code != 0:
        return {"deleted": False, "reason": f"origin refused the delete: {out[-300:]}"}
    return {"deleted": True, "reason": f"every commit of {branch} is on {target}"}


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
