"""Git facts and the integration merge, on the controller's own checkout.

Software reads exact SHAs from the remote, builds the review diff, and prepares, checks,
commits and pushes the merge of the exact reviewed SHA, never with force.  The Chief of Staff
attends every merge in between (chief_merge.py).  Every function fails closed with a ConfigError.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .branches import is_protected, protected_set, sanitize_ref
from .config import Config
from .models import ConfigError

__all__ = ["BranchMoved", "local_checkout", "rules_checkout", "fetch", "remote_sha", "is_ancestor", "review_base", "review_diff", "OpenMerge",
           "open_merge", "take_side", "index_entries", "blob", "unchanged_since", "unstaged", "commit_and_push",
           "close_merge",
           "copy_branch", "commit_patch", "prune_merge_worktrees", "fast_forward", "delete_branch"]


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


_RULES_LOCK = threading.Lock()


def rules_branch(config: Config, project: str, scenario: str | None = None) -> str | None:
    """The branch whose rules the Chief of Staff follows for ``project``: the integration branch
    of ``scenario``, or of the project's enabled routine with one; None when there is none."""
    named = config.scenarios.get(scenario) if scenario else None
    candidates = [named] if named else [s for s in config.scenarios.values() if s.enabled]
    for candidate in candidates:
        if candidate and candidate.integration_branch and project in candidate.projects:
            return candidate.integration_branch
    return None


def rules_checkout(config: Config, project: str, scenario: str | None = None) -> str:
    """Where the Chief of Staff reads the project's rules and code: a detached worktree at the
    integration branch's current tip, kept in ``<local_work_dir>/rules/<project>`` and moved to
    each new tip (only changed files are written; one copy, not one per tip, since a copy of the
    workspace is about 450 MB).

    The local checkout itself stays on the repository's base branch and only its remote refs are
    fetched, so a Chief working there read rules days older than the integration branch the
    loop works on (24 Nov 2026: the 22 Nov deferred-checks rule was missing, and the Chief kept
    recommending holds the rule ends).  Without an integration branch, or when the worktree
    cannot be made, the local checkout is returned as before."""
    repo = local_checkout(config, project)
    branch = rules_branch(config, project, scenario)
    if not branch:
        return repo
    tree = config.paths.local_work_dir / "rules" / project
    with _RULES_LOCK:
        try:
            fetch(repo)
            tip = remote_sha(repo, branch)
            if tip is None:
                return repo
            if not (tree / ".git").exists():
                _git(repo, "worktree", "prune")
                tree.parent.mkdir(parents=True, exist_ok=True)
                _must(repo, "worktree", "add", "--quiet", "--detach", str(tree), tip)
            elif _git(str(tree), "rev-parse", "HEAD")[1] != tip:
                _must(str(tree), "checkout", "--detach", "--force", tip)
        except ConfigError:
            return repo
    return str(tree)


def fetch(repo: str) -> None:
    _must(repo, "fetch", "--prune", "origin")


def has_file(repo: str, sha: str, path: str) -> bool:
    """Whether commit ``sha`` holds the file ``path``."""
    return _git(repo, "cat-file", "-e", f"{sha}:{path}")[0] == 0


def added_lines(repo: str, older: str, newer: str) -> int:
    """Lines the branch's own commits added from ``older`` to ``newer`` (0 when git cannot tell).

    Only the commits made on the branch count: a fixer that brings the integration branch in
    merges other lanes' work, which is not its fix (14 Dec 2026: M17-12's "fixes added 4253
    lines" were mostly merged lanes, so the owner was asked after two rounds instead of three)."""
    code, out = _git(repo, "log", "--first-parent", "--no-merges", "--numstat", "--format=",
                     f"{older}..{newer}")
    if code != 0:
        return 0
    return sum(int(n) for n in re.findall(r"^(\d+)\t", out, re.M))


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


def document_diff(repo: str, target_sha: str, head_sha: str, paths: list[str]) -> str:
    """What ``head_sha`` changed in ``paths`` since it left ``target_sha`` (their merge base), as a
    diff; '' when git cannot tell."""
    code, out = _git(repo, "diff", "--no-color", f"{target_sha}...{head_sha}", "--", *paths)
    return out if code == 0 else ""


def merge_changes(merge: "OpenMerge", paths: list[str]) -> list[str]:
    """The ``paths`` an open merge changes on its target: the merged content differs from the
    target's tip (``start``), or the file is in conflict.  All of them when git cannot tell."""
    if not paths:
        return []
    code, out = _git(str(merge.work), "diff", "--cached", "--name-only", merge.start, "--", *paths)
    if code != 0:
        return list(paths)
    differ = set(_names(out))
    return [path for path in paths if path in differ or path in merge.conflicted]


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
    # every file the branch itself changed since its merge base with the integration branch
    changed: tuple[str, ...] = ()
    # the target's tip when the worktree was opened: a merge stage chains several branches on
    # it and pushes once, leased on this tip (``start`` moves to each chained merge's base)
    opened_at: str = ""
    # the target's tip before the stage's first lane: what the stage gate compares with
    # (``opened_at`` moves to each pushed lane, owner 8 Dec 2026)
    stage_start: str = ""


def open_merge(config: Config, project: str, repo: str, work_dir: Path,
               *, source_branch: str, source_sha: str, target: str, start_from: str | None = None) -> OpenMerge:
    """Start merging exactly ``source_sha`` into ``target`` in ``work_dir``, without committing.

    ``target`` is created from ``start_from`` (a branch) when it does not exist yet, or from the
    project's base branch without one.  With ``start_from``, ``changed`` lists only the source's
    own changes beyond ``start_from``.  The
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
    origin = start_from or repository.base_branch
    start = existing or remote_sha(repo, origin)
    if start is None:
        raise ConfigError(f"neither origin/{target} nor origin/{origin} exists")
    work_dir.parent.mkdir(parents=True, exist_ok=True)
    _must(repo, "worktree", "add", "--quiet", "--detach", str(work_dir), start)
    opened = OpenMerge(work_dir, target, source_sha, start, existing is None, [], [], opened_at=start,
                       stage_start=start)
    _begin(repo, opened, source_sha, start_from)
    return opened


def merge_next(repo: str, merge: OpenMerge, *, source_branch: str, source_sha: str,
               start_from: str | None = None) -> None:
    """Chain a further branch's merge in an open worktree whose earlier merges are committed
    locally (a merge stage, owner 6 Dec 2026): the worktree's HEAD is the new ``start``."""
    current = remote_sha(repo, source_branch)
    if current != source_sha:
        raise BranchMoved(
            f"branch {source_branch} moved since this run recorded it ({source_sha[:12]} recorded, "
            f"{(current or 'missing')[:12]} now); refusing to merge work the run has not seen"
        )
    merge.start = _must(str(merge.work), "rev-parse", "HEAD")
    merge.source_sha, merge.already_merged = source_sha, False
    merge.conflicted, merge.overlap, merge.changed = [], [], ()
    _begin(repo, merge, source_sha, start_from)


def _begin(repo: str, opened: OpenMerge, source_sha: str, start_from: str | None) -> None:
    """Run ``git merge --no-commit`` of ``source_sha`` onto ``opened.start`` and record what it did."""
    work_dir, start = opened.work, opened.start
    if is_ancestor(repo, source_sha, start):
        opened.already_merged = True   # nothing to merge: the integration branch has it already
        return
    _git(str(work_dir), "merge", "--no-ff", "--no-commit", source_sha)
    opened.conflicted = _names(_git(str(work_dir), "diff", "--name-only", "--diff-filter=U")[1])
    base = _must(str(work_dir), "merge-base", start, source_sha)
    # Into a batch branch (``start_from`` is the integration branch): what the source carries from
    # the integration branch is not its own change; it is in the integration branch already.  A
    # lane updated from the integration branch after the batch was cut would otherwise count the
    # integration fixes (an owner document among them) as its own (24 Nov 2026, L96).
    own = base
    if start_from and (integration := remote_sha(repo, start_from)):
        own = _must(str(work_dir), "merge-base", integration, source_sha)
    opened.changed = tuple(_names(_must(str(work_dir), "diff", "--name-only", f"{own}..{source_sha}")))
    both = set(_names(_must(str(work_dir), "diff", "--name-only", f"{base}..{start}")))
    opened.overlap = sorted(both & set(opened.changed) - set(opened.conflicted))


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


def unchanged_since(merge: OpenMerge, older: str, paths: list[str]) -> list[str]:
    """The ``paths`` whose content on the merge's target (``start``) is what it was at ``older``;
    none when git cannot tell (``older`` not given or no longer in the repository)."""
    if not older or not paths:
        return []
    if older == merge.start:
        return list(paths)
    code, out = _git(str(merge.work), "diff", "--name-only", "--no-renames", "-z", older, merge.start)
    if code != 0:
        return []
    changed = set(out.split("\0"))
    return [path for path in paths if path not in changed]


def unstaged(merge: OpenMerge) -> list[str]:
    """Tracked files changed in the worktree but not staged (left out of the commit)."""
    return _names(_must(str(merge.work), "diff", "--name-only"))


def commit_local(merge: OpenMerge, message: str) -> str:
    """Commit the attended merge in its worktree and check its parents; nothing is pushed."""
    work = str(merge.work)
    if merge.already_merged:
        return merge.start
    _must(work, "commit", "--no-edit", "-m", message)
    merged = _must(work, "rev-parse", "HEAD")
    parents = _must(work, "rev-list", "--parents", "-n", "1", merged).split()[1:]
    if parents != [merge.start, merge.source_sha]:
        raise ConfigError("the merge commit's parents are not the integration tip and the reviewed commit")
    return merged


def drop_merge(merge: OpenMerge) -> None:
    """Take an uncommitted merge out of the worktree: back to its ``start``, nothing left over."""
    work = str(merge.work)
    _git(work, "merge", "--abort")
    _must(work, "reset", "--quiet", "--hard", merge.start)
    _must(work, "clean", "-fdq")


def commit_repair(merge: OpenMerge, message: str) -> str:
    """Commit what the Chief staged on top of a stage's merges (a repair the combination needs)."""
    _must(str(merge.work), "commit", "--no-edit", "-m", message)
    return _must(str(merge.work), "rev-parse", "HEAD")


def push_stage(merge: OpenMerge) -> str:
    """Push the worktree's HEAD (a stage's chained merges) onto ``opened_at``, the tip last pushed."""
    work = str(merge.work)
    head = _must(work, "rev-parse", "HEAD")
    if head == merge.opened_at:
        return head
    if not merge.created and not is_ancestor(work, merge.opened_at, head):
        raise ConfigError(f"the merge stage into {merge.target} is not a fast-forward of its tip")
    lease = "" if merge.created else merge.opened_at
    code, out = _git(work, "push", f"--force-with-lease=refs/heads/{merge.target}:{lease}",
                     "origin", f"HEAD:refs/heads/{merge.target}")
    if code != 0:
        raise ConfigError(f"{merge.target} changed during the merge or refused the push: {out[-400:]}")
    return head


def commit_and_push(merge: OpenMerge, message: str) -> str:
    """Commit the attended merge, check its parents, and push it only onto the tip it started from."""
    work = str(merge.work)
    if merge.already_merged:
        return merge.start
    merged = commit_local(merge, message)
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


def fast_forward(repo: str, target: str, start: str, sha: str) -> str:
    """Move ``target`` from exactly ``start`` to ``sha``, a commit that contains it; refused when
    ``target`` moved meanwhile or ``sha`` does not contain ``start``."""
    if not is_ancestor(repo, start, sha):
        raise ConfigError(f"{sha[:12]} is not a fast-forward of {target} at {start[:12]}")
    code, out = _git(repo, "push", f"--force-with-lease=refs/heads/{target}:{start}",
                     "origin", f"{sha}:refs/heads/{target}")
    if code != 0:
        raise ConfigError(f"{target} changed or refused the push: {out[-400:]}")
    return sha


def delete_branch(repo: str, branch: str, sha: str) -> bool:
    """Delete ``branch`` on the remote only while it is still at ``sha``; False when it moved or
    was already gone."""
    code, _ = _git(repo, "push", f"--force-with-lease=refs/heads/{branch}:{sha}", "origin", f":refs/heads/{branch}")
    return code == 0


def close_merge(repo: str, merge: OpenMerge | None, work_dir: Path) -> None:
    """Drop whatever was not committed and remove the worktree."""
    if merge is not None and not merge.already_merged:
        _git(str(work_dir), "merge", "--abort")
    _git(repo, "worktree", "remove", "--force", str(work_dir))


@contextmanager
def _private_index(repo: str, author: tuple[str, str]):
    """A git runner on ``repo`` with a private index file and ``author``: commits are made without
    touching the checkout or its worktree."""
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index"),
               "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1],
               "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1]}

        def run(*args: str, stdin: str | None = None) -> str:
            done = subprocess.run(["git", "-C", repo, *args], input=stdin, capture_output=True, text=True,
                                  env=env, check=False)
            if done.returncode != 0:
                raise ConfigError(f"git {' '.join(args[:2])} failed: {(done.stderr or done.stdout)[-400:]}")
            return done.stdout.strip()

        yield run


def _commit_file(repo: str, parent: str, path: str, content: str, message: str, author: tuple[str, str]) -> str:
    """A commit on ``parent`` that adds ``path`` with ``content``, made with a private index file:
    the checkout and its worktree are not touched.  Returns the new commit's id."""
    with _private_index(repo, author) as run:
        blob = run("hash-object", "-w", "--stdin", stdin=content)
        run("read-tree", parent)
        run("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        return run("commit-tree", run("write-tree"), "-p", parent, "-m", message)


def commit_patch(repo: str, parent: str, branch: str, patch: Path, message: str, author: tuple[str, str]) -> str:
    """Commit the saved patch ``patch`` (made from ``parent``, wip_carry) on ``parent`` and push it
    as ``branch``'s next commit, never with force: a branch that moved past ``parent`` refuses it
    (owner, 14 Dec 2026: the Chief of Staff pushes a stopped lane's unfinished work).  The checkout
    is not touched.  Returns the new commit's id."""
    with _private_index(repo, author) as run:
        run("read-tree", parent)
        run("apply", "--cached", "--binary", str(patch))
        tree = run("write-tree")
        if tree == run("rev-parse", f"{parent}^{{tree}}"):
            raise ConfigError("the saved work changes nothing on the branch")
        sha = run("commit-tree", tree, "-p", parent, "-m", message)
    _must(repo, "push", "origin", f"{sha}:refs/heads/{branch}")
    return sha


def copy_branch(config: Config, project: str, source: str, target: str, *,
                first_file: tuple[str, str, str, tuple[str, str]] | None = None) -> dict[str, str]:
    """Create ``target`` on origin as a copy of ``source``; never overwrites a branch.

    Used when the owner asks the Chief of Staff to prepare a working branch for a
    routine (for example a copy of the project's working line for a benchmark run).
    ``first_file`` (path, content, message, (author name, email)) puts one commit adding that
    file on top of ``source`` (a change task's scope file); ``sha`` is then that commit.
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
    tip = _commit_file(repo, sha, *first_file) if first_file else sha
    _must(repo, "push", "origin", f"{tip}:refs/heads/{target}")
    return {"branch": target, "source": source, "sha": tip, "source_sha": sha}


def merge_scratch_root(config: Config) -> Path:
    """Where a merge keeps its scratch folder: beside its worktrees, so a merge worked on the test
    queue's shared root has its scratch there too and the test machine sees it without a copy
    (5 Dec 2026: copies of merge scratch folders the merge never removed filled the shared disk)."""
    return config.paths.merges.parent if config.paths.merge_work_dir else Path(tempfile.gettempdir())


def prune_merge_worktrees(config: Config) -> None:
    """Remove merge worktrees and merge scratch folders a crash or a restart left behind, on every
    local checkout.  Called when the loop starts, before any merge can run."""
    import shutil
    for root in dict.fromkeys((merge_scratch_root(config), Path(tempfile.gettempdir()))):
        for leftover in root.glob("merge-scratch-*") if root.is_dir() else ():
            if leftover.is_symlink() or not leftover.is_dir():
                leftover.unlink(missing_ok=True)
            else:
                shutil.rmtree(leftover, ignore_errors=True)
    folder = config.paths.merges
    for project in config.repositories:
        try:
            repo = local_checkout(config, project)
        except ConfigError:
            continue
        _git(repo, "worktree", "prune")
    if folder.is_dir():
        for leftover in folder.iterdir():
            shutil.rmtree(leftover, ignore_errors=True)
