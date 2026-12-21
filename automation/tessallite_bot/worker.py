"""Worker runner — executes one job on the target host.

The worker is started detached on the worker machine by the coordinator.  It:

1. takes the machine lock (an ordinary OS-level file lock),
2. verifies the checkout, the Git remote, the branch and the worktree state,
3. runs the configured coding agent with the assigned task,
4. writes ``result.json`` atomically with the *actual* exit codes and SHAs.

Every value it uses arrives in the job payload, which the coordinator renders
from the configuration file.  Nothing about a particular site is built in.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:  # package import when run as ``python -m tessallite_bot.worker``
    from . import job_sweep
    from .agents import run_agent
    from .branches import is_protected, protected_set, protected_write_allowed
    from .models import AgentConfig, AgentContext
    from .wip_carry import apply_resume, save_wip, tree_snapshot
except ImportError:  # direct execution from a copied directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import job_sweep  # type: ignore
    from agents import run_agent  # type: ignore
    from branches import is_protected, protected_set, protected_write_allowed  # type: ignore
    from models import AgentConfig, AgentContext  # type: ignore
    from wip_carry import apply_resume, save_wip, tree_snapshot  # type: ignore

__all__ = ["main", "execute_job"]

# git's words when it refuses to remove a worktree with changes, and when it could not delete files
DIRTY_REFUSAL = "contains modified or untracked files"
DELETE_FAILURE = "failed to delete"


def _last_said(run) -> str:
    """The tool's own last line, for a failed job's error: it says why ("Not logged in", "the
    model is not supported") and the owner needs that, not only an exit code."""
    said = [line.strip() for line in (run.stderr or run.stdout or "").splitlines() if line.strip()]
    return f" (its last message: {said[-1][:300]})" if said else ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git(repo: str, *args: str, check: bool = False) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", "-C", repo, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output = completed.stdout.decode("utf-8", "replace").strip()
    if check and completed.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {output}")
    return completed.returncode, output


def _test_wait(workdir: str) -> Callable[[], bool]:
    """True while a test request of this job waits in the test queue: test-slot
    (deploy/oracle-vm1/test-slot) keeps a lock on a marker in the work tree's git folder while it
    waits, and the agent's time limit stands still meanwhile (owner, 15 Dec 2026).  A marker whose
    lock can be taken was left by a request that has gone, and does not count."""
    code, git_dir = _git(workdir, "rev-parse", "--absolute-git-dir")
    folder = Path(git_dir) if code == 0 and git_dir else None

    def waiting() -> bool:
        for mark in folder.glob("test-slot-waiting.*") if folder else ():
            try:
                with mark.open("rb") as handle:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            except OSError:
                continue
        return False
    return waiting


def write_seed_files(workdir: str, files: dict[str, str]) -> list[str]:
    """Write each seed file into the worktree; a path that is absolute or leaves it is skipped."""
    root = Path(workdir).resolve()
    written = []
    for name, text in files.items():
        target = (root / name).resolve()
        if Path(name).is_absolute() or root not in target.parents:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        written.append(name)
    return written


def _seeded(payload: dict[str, Any], result: dict[str, Any]) -> dict[str, str]:
    """The files the worker seeded into this job's worktree, with what it wrote."""
    files = payload.get("seed_files") or {}
    return {name: files[name] for name in result.get("seeded") or [] if name in files}


def _acquire_lock(lock_path: Path, wait_seconds: float):
    """Take the machine lock; return the open handle (kept alive) or None."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+")
    deadline = time.time() + max(wait_seconds, 0.0)
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            if time.time() >= deadline:
                handle.close()
                return None
            time.sleep(1.0)


def _release_lock(handle) -> None:
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


# --------------------------------------------------------------------------
# pre-flight and policy checks (spec §7)
# --------------------------------------------------------------------------


def _branch_state(repo: str) -> dict[str, str]:
    """Every local branch and the commit it points at."""
    code, out = _git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
    if code != 0:
        return {}
    state: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            state[parts[0]] = parts[1]
    return state


def _tree_changes(workdir: str, before: str, after: str) -> list[str]:
    code, out = _git(workdir, "diff-tree", "-r", "--name-only", before, after)
    return [line for line in out.splitlines() if line.strip()] if code == 0 else []


_REVISION = re.compile(r"\b[0-9a-f]{7,40}\b")


def _requested_revisions(repo: str, text: str) -> list[dict[str, Any]]:
    """Commit ids named in the job's own wording, and what they resolve to here."""
    found = []
    for ref in dict.fromkeys(_REVISION.findall(text or "")):
        code, full = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        found.append({"ref": ref, "commit": full if code == 0 else None})
    return found


def _made_by_job(repo: str, sha: str | None, start_sha: str | None) -> bool:
    """A pushed commit is this job's own when the job's checkout had it at HEAD (its HEAD
    reflog: the commits it made or moved to) and it grows from the job's start.

    Existing in the checkout is not enough: the repository can be shared with the controller,
    whose fetches bring in someone else's push to a protected branch during the job.  Without
    a reflog the older test (the commit exists here) is kept."""
    if not sha or _git(repo, "cat-file", "-e", f"{sha}^{{commit}}")[0] != 0:
        return False
    code, visited = _git(repo, "reflog", "show", "--format=%H", "HEAD")
    if code == 0 and visited.strip() and sha not in visited.split():
        return False
    return not start_sha or _git(repo, "merge-base", "--is-ancestor", start_sha, sha)[0] == 0


def _free_branch(repo: str, branch: str, keep: str) -> tuple[bool, str]:
    """Detach any other worktree that still holds ``branch`` (left by an earlier job), so a
    new job can take it; the old files stay for inspection."""
    code, listing = _git(repo, "worktree", "list", "--porcelain")
    if code != 0:
        return False, listing
    path = None
    for line in listing.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line == f"branch refs/heads/{branch}" and path and Path(path) != Path(keep):
            code, out = _git(path, "checkout", "--detach")
            if code != 0:
                return False, f"branch {branch} is held by {path}: {out}"
    return True, ""


def _remote_refs(repo: str) -> dict[str, str]:
    """Every remote branch and the commit it points at (best effort)."""
    try:
        completed = subprocess.run(
            ["git", "-C", repo, "ls-remote", "--heads", "origin"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    refs: dict[str, str] = {}
    for line in completed.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs[parts[1].replace("refs/heads/", "")] = parts[0]
    return refs


def _agent_binary_available(command: str) -> bool:
    """Is the configured agent binary usable on this host?"""
    if not command:
        return False
    if os.path.sep in command:
        return os.path.isfile(command) and os.access(command, os.X_OK)
    return shutil.which(command) is not None


def _foreign_agent_processes(command: str, repo: str) -> list[dict[str, Any]]:
    """Agent processes that are already running on this host.

    A process counts only when the executable it runs *is* the configured agent
    binary — a helper that merely mentions the name (a plugin daemon, a browser
    host) is not an agent session.  The worker's own process is excluded; a
    process whose working directory is this checkout is reported as a collision
    risk.
    """
    binary = Path(command).name
    if not binary:
        return []
    try:
        completed = subprocess.run(
            ["ps", "-eo", "pid=,etimes=,args="],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    found: list[dict[str, Any]] = []
    own_pid = os.getpid()
    for line in completed.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        if pid == own_pid:
            continue
        cmd = parts[2].strip()
        argv0 = cmd.split()[0] if cmd.split() else ""
        if Path(argv0).name != binary:
            continue
        cwd = ""
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            cwd = ""
        found.append(
            {
                "pid": pid,
                "elapsed_seconds": int(parts[1]) if parts[1].isdigit() else None,
                "cmd": cmd[:200],
                "cwd": cwd,
                "same_checkout": bool(cwd) and os.path.realpath(cwd) == os.path.realpath(repo),
            }
        )
    return found


def _session_folder(store: str, workdir: str) -> Path:
    return Path(os.path.expanduser(store)) / re.sub(r"[^A-Za-z0-9]", "-", workdir)


def _agent_session(agent_cfg: dict[str, Any], earlier: dict[str, Any] | None,
                   workdir: str) -> tuple[list[str], dict[str, Any] | None]:
    """The harness arguments that start or continue a kept conversation, and its record.

    An earlier attempt's conversation on this machine is copied into this worktree's folder of
    the store, so the harness finds it from the new working directory, and continued; without
    one a new conversation with a known id starts.  ``([], None)`` for a harness that keeps none."""
    store = str(agent_cfg.get("session_store") or "")
    starting = list(agent_cfg.get("session_args") or [])
    if not store or not starting:
        return [], None
    earlier = earlier or {}
    source = (_session_folder(store, str(earlier.get("workdir") or "")) / f"{earlier.get('id')}.jsonl"
              if earlier.get("id") else None)
    if source is not None and source.is_file() and agent_cfg.get("resume_args"):
        target = _session_folder(store, workdir)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target / source.name)
        session = str(earlier["id"])
        return ([t.replace("{session}", session) for t in agent_cfg["resume_args"]],
                {"id": session, "workdir": workdir, "resumed": True})
    session = str(uuid.uuid4())
    return [t.replace("{session}", session) for t in starting], {"id": session, "workdir": workdir, "resumed": False}


def _resume_note(resume: dict[str, Any], report: dict[str, Any]) -> str:
    """The prompt note about an earlier attempt's work; the wording arrives in the payload."""
    if report.get("conflicts") and resume.get("note_conflicts"):
        template = resume["note_conflicts"]
    else:
        template = resume.get("note_applied" if report.get("applied") else "note_unapplied") or ""
    values = {"plan": report.get("from_plan") or "", "reason": report.get("reason") or "",
              "files": ", ".join(report.get("files") or resume.get("files") or []),
              "conflicts": ", ".join(report.get("conflicts") or []), "patch": report.get("patch") or ""}
    return template.format_map(values)


def _end_job_processes(sweep: dict[str, Any], worker_cfg: dict[str, Any]) -> dict[str, Any]:
    """Stop the job's marked processes, then remove the containers it left running."""
    report: dict[str, Any] = {"processes_stopped": [], "containers_removed": []}
    if worker_cfg.get("stop_job_processes", True):
        report["processes_stopped"] = job_sweep.stop_marked(
            sweep["token"], float(worker_cfg.get("job_process_grace_seconds", 10.0)))
    if worker_cfg.get("remove_job_containers", True):
        containers = job_sweep.remove_job_containers(sweep.get("containers"), sweep["roots"])
        report["containers_removed"] = containers["removed"]
        if containers.get("error"):
            report["containers_error"] = containers["error"]
    return report


def execute_job(payload: dict[str, Any], job_dir: Path) -> dict[str, Any]:
    """Run the job described by ``payload`` and return the result document."""
    job_dir = Path(job_dir).expanduser().resolve()
    job_dir.mkdir(parents=True, exist_ok=True)

    machine = payload["machine"]
    mode = payload["mode"]
    repo = payload["repo"]
    git_cfg = payload.get("git") or {}
    worker_cfg = payload.get("worker") or {}
    agent_cfg = payload.get("agent") or {}

    result: dict[str, Any] = {
        "plan_id": payload.get("plan_id"),
        "job_id": payload.get("job_id"),
        "machine": machine,
        "bot_id": payload.get("bot_id"),
        "agent": payload.get("agent_name"),
        "mode": mode,
        "state": "RUNNING",
        "start_sha": None,
        "end_sha": None,
        "commands": [],
        "artifacts": [],
        "error": None,
        "started_utc": _now(),
        "finished_utc": None,
    }

    def record(argv: list[str], exit_code: int, output: str = "") -> None:
        result["commands"].append(
            {"argv": argv, "exit_code": exit_code, "output": output[-4000:]}
        )

    sweep: dict[str, Any] = {}

    # -- 1. machine lock --------------------------------------------------
    lock_path = Path(payload["lock_path"])
    handle = _acquire_lock(lock_path, float(worker_cfg.get("lock_wait_seconds", 0.0)))
    if handle is None:
        result["state"] = "QUEUED"
        result["error"] = f"machine {machine!r} is busy (lock held: {lock_path})"
        result["finished_utc"] = _now()
        return result

    try:
        # finished jobs' folders on this machine go after the controller's retention, once a day;
        # the controller collected their results long before (no setting sent: nothing goes).
        # Only in the controller's layout, <state>/jobs/<plan>/<job>, and only plans' folders
        prefix = job_sweep.plan_prefix(job_dir.parent.name)
        if prefix and job_dir.parent.parent.name == "jobs":
            swept_jobs = job_sweep.sweep_old_folders(
                job_dir.parent.parent, float(worker_cfg.get("folder_retention_days", 0)),
                job_sweep.plan_folders(prefix), keep={job_dir.parent.name})
            if swept_jobs:
                result["swept_job_folders"] = len(swept_jobs)

        # -- 2. repository checks ----------------------------------------
        if not repo or not Path(repo).is_dir():
            result["state"] = "BLOCKED"
            result["error"] = f"checkout path is missing: {repo!r}"
            return result

        code, remote = _git(repo, "remote", "get-url", "origin")
        record(["git", "-C", repo, "remote", "get-url", "origin"], code, remote)
        allowed = list(git_cfg.get("allowed_remotes") or [])
        if worker_cfg.get("verify_remote_before_run", True) and allowed:
            if code != 0 or remote not in allowed:
                result["state"] = "BLOCKED"
                result["error"] = (
                    f"origin remote {remote!r} is not an authorised mirror "
                    f"(allowed: {', '.join(allowed)})"
                )
                return result

        code, branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        record(["git", "-C", repo, "rev-parse", "--abbrev-ref", "HEAD"], code, branch)
        wanted_branch = payload.get("branch")
        writes = bool(payload.get("writes"))
        mode_allows_main = bool(payload.get("mode_allows_main"))
        branch_policy = payload.get("branch_policy") or {}
        # fail closed: main is protected even when the payload carries no list
        protected = protected_set(
            worker_cfg.get("protected_branches"), branch_policy.get("protected")
        )
        allowed_protected = tuple(branch_policy.get("allow_protected_writes") or ())
        create_branch = bool(branch_policy.get("create_branch"))
        use_worktree = bool(payload.get("create_worktree")) and bool(payload.get("worktree_root"))
        if create_branch and not use_worktree:
            result["state"] = "BLOCKED"
            result["error"] = (
                f"the job asks for a new branch {wanted_branch!r}, which needs a dedicated "
                f"worktree; machine {machine!r} has no worktree_root/create_worktree configured"
            )
            return result
        if create_branch and not wanted_branch:
            result["state"] = "BLOCKED"
            result["error"] = "the job asks for a new branch but carries no branch name"
            return result
        if wanted_branch and not use_worktree and branch != wanted_branch:
            result["state"] = "BLOCKED"
            result["error"] = (
                f"checked-out branch {branch!r} is not the branch named in the plan "
                f"({wanted_branch!r}); refusing to switch or continue silently"
            )
            return result
        target_branch = wanted_branch or (branch if not use_worktree else None)
        if writes and target_branch and not protected_write_allowed(
            target_branch, protected, allowed_protected, mode_allows_main
        ):
            result["state"] = "BLOCKED"
            result["error"] = (
                f"branch {target_branch!r} is protected; the configuration does not allow "
                "this job to write to it"
            )
            return result

        code, status = _git(repo, "status", "--porcelain")
        record(["git", "-C", repo, "status", "--porcelain"], code, status)
        changed_paths = [line[3:] for line in status.splitlines() if line.strip()]
        if changed_paths and worker_cfg.get("require_clean_worktree", False):
            result["state"] = "BLOCKED"
            result["error"] = (
                "worktree is not clean and the configuration requires a clean worktree: "
                + ", ".join(changed_paths[:20])
            )
            return result
        result["artifacts"].extend(changed_paths)

        if git_cfg.get("fetch_before_run"):
            named_remote = git_cfg.get("remote_url")
            fetch_args = ["fetch", "--prune"]
            if named_remote:
                fetch_args.append(named_remote)
            else:
                fetch_args = ["fetch", "--all", "--prune"]
            code, fetch_out = _git(repo, *fetch_args)
            record(["git", "-C", repo, *fetch_args], code, fetch_out)
            if code != 0:
                result["state"] = "BLOCKED"
                result["error"] = f"git fetch failed: {fetch_out}"
                return result

        code, sha = _git(repo, "rev-parse", "HEAD")
        record(["git", "-C", repo, "rev-parse", "HEAD"], code, sha)
        result["start_sha"] = sha if code == 0 else None

        # -- 2b. optional dedicated worktree --------------------------------
        workdir = repo
        own_space = ""   # the folder only this job (or its Bot) works in
        worktree_root = payload.get("worktree_root")
        create_worktree = bool(payload.get("create_worktree"))
        if create_worktree and worktree_root:
            # Bot work is isolated by identity, and then by individual job.
            bot_id = payload.get("bot_id")
            base_space = Path(worktree_root).expanduser()
            if isinstance(bot_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", bot_id):
                base_space = base_space / "bots" / bot_id
                own_space = str(base_space)
            # Existing machine-only jobs retain their original worktree paths.
            workdir = str(base_space / f"{payload.get('plan_id')}_{payload.get('job_id')}")
            Path(workdir).parent.mkdir(parents=True, exist_ok=True)
            # worktrees kept for their unsaved work (or left by a crash) go after the retention
            swept = job_sweep.sweep_kept_worktrees(
                repo, str(base_space), str(job_dir.parent.parent),
                float(worker_cfg.get("kept_worktree_hours", 48)),
                str(worker_cfg.get("leftover_cleanup_image") or ""), workdir)
            if swept:
                result["swept_worktrees"] = swept
            # the job's own scratch folder, removed when it ends (temporary files point there)
            scratch = str(base_space / job_sweep.SCRATCH / Path(workdir).name)
            Path(scratch, "tmp").mkdir(parents=True, exist_ok=True)
            result["scratch"] = scratch
            if create_branch:
                # a new branch, started from the configured base (or the current commit)
                base = branch_policy.get("base_ref") or sha
                wt_args = ["worktree", "add", "--quiet", "-b", wanted_branch, workdir, base]
            elif wanted_branch:
                # attached, so the agent's commits move the named branch; start from the
                # remote tip (fetched now), never from a stale local copy
                fetch_args = ["fetch", "origin", f"+refs/heads/{wanted_branch}:refs/remotes/origin/{wanted_branch}"]
                code, fetch_out = _git(repo, *fetch_args)
                record(["git", "-C", repo, *fetch_args], code, fetch_out)
                if code != 0:
                    result["state"] = "BLOCKED"
                    result["error"] = f"cannot fetch branch {wanted_branch}: {fetch_out}"
                    return result
                freed, why = _free_branch(repo, wanted_branch, workdir)
                if not freed:
                    result["state"] = "BLOCKED"
                    result["error"] = why
                    return result
                wt_args = ["worktree", "add", "--quiet", "-B", wanted_branch, workdir, f"origin/{wanted_branch}"]
            else:
                wt_args = ["worktree", "add", "--quiet", "--detach", workdir, sha]
            code, wt_out = _git(repo, *wt_args)
            record(["git", "-C", repo, *wt_args], code, wt_out)
            if code != 0:
                result["state"] = "BLOCKED"
                result["error"] = f"cannot create the dedicated worktree: {wt_out}"
                return result
            result["worktree"] = workdir
            code, wt_sha = _git(workdir, "rev-parse", "HEAD")
            record(["git", "-C", workdir, "rev-parse", "HEAD"], code, wt_sha)
            result["start_sha"] = wt_sha if code == 0 else result["start_sha"]

        # an earlier attempt's unfinished work, applied uncommitted (merged when the branch moved on)
        resume = payload.get("resume") or None
        if resume and use_worktree and writes and resume.get("patch_b64"):
            result["resume"] = apply_resume(workdir, result.get("start_sha"), resume, job_dir,
                                            keep_dir=result.get("scratch"))
        # files the job commits with its change (the owner's decisions file), written last
        if use_worktree and writes and payload.get("seed_files"):
            result["seeded"] = write_seed_files(workdir, payload["seed_files"])

        # -- 2c. pre-flight: the agent must exist, and the host must be free ---
        agent_command = agent_cfg.get("command") or ""
        agent_available = _agent_binary_available(agent_command)
        result["preflight"] = {
            "agent_command": agent_command,
            "agent_available": agent_available,
            "foreign_agents": [],
        }
        if not agent_available:
            result["state"] = "BLOCKED"
            result["error"] = (
                f"the agent {agent_command!r} is not installed or not executable on "
                f"host {machine!r}"
            )
            result["finished_utc"] = _now()
            return result

        if worker_cfg.get("detect_foreign_agents", True):
            foreign = _foreign_agent_processes(agent_command, repo)
            result["preflight"]["foreign_agents"] = foreign
            colliding = [p for p in foreign if p.get("same_checkout")]
            if colliding and worker_cfg.get("block_on_foreign_agent", False):
                result["state"] = "BLOCKED"
                result["error"] = (
                    "another agent is already working in this checkout (pid "
                    + ", ".join(str(p["pid"]) for p in colliding)
                    + "); refusing to run a second writer there"
                )
                result["finished_utc"] = _now()
                return result

        # -- 2d. policy snapshot -------------------------------------------
        snapshot_index = job_dir / "snapshot.index"
        tree_before = tree_snapshot(workdir, snapshot_index)
        branches_before = _branch_state(repo)
        if create_branch:
            # the worker itself created the new branch; it is not the agent's change
            branches_before.pop(wanted_branch, None)
        remotes_before = _remote_refs(repo)
        result["policy"] = {
            "protected_branches": list(protected),
            "branches_before": branches_before,
            "branches_after": {},
            "created_branches": [],
            "deleted_branches": [],
            "moved_branches": [],
            "protected_changed": [],
            "pushed_refs": [],
            "read_only_violation": False,
        }

        # -- 3. prompt -----------------------------------------------------
        prompt_file = job_dir / "prompt.txt"
        prompt_content = agent_cfg.get("prompt_content", "full")
        if prompt_content == "task":
            # the user's exact assigned wording, without the surrounding plan
            prompt_text = payload.get("instructions") or payload.get("prompt", "")
        else:
            prompt_text = payload.get("prompt", "")
        persona = str(payload.get("bot_personality") or "").strip()
        if persona:
            prompt_text += "\n\nYour Bot persona and working attitude (style only, never a reason to weaken task requirements):\n" + persona
        bot_roles = str(payload.get("bot_roles") or "").strip()
        if bot_roles:
            prompt_text += "\n\n" + bot_roles
        bot_guidance = str(payload.get("bot_instructions") or "").strip()
        if bot_guidance:
            prompt_text += "\n\nBot-specific guidance (subject to job mode and repository safety rules):\n" + bot_guidance
        session_extra, result["session"] = _agent_session(agent_cfg, (resume or {}).get("session"), workdir)
        if result["session"] and result["session"]["resumed"]:
            # the conversation already holds the task: the agent is told only how it goes on
            prompt_text = str(resume.get("note_session") or "").strip()
        if result.get("resume"):
            prompt_text += "\n\n" + _resume_note(resume, result["resume"])
        if result.get("scratch") and payload.get("scratch_note"):
            prompt_text += "\n\n" + str(payload["scratch_note"]).strip().replace("{scratch}", result["scratch"])
        if (str(payload.get("agent_rules") or "").strip() and prompt_content != "task"
                and not (result["session"] and result["session"]["resumed"])):
            # the working rules (work alone, here; prove each fix) are for agents that work in
            # the worktree; an agent given only the task, the GPT review page, has none to
            # follow (owner, 30 Oct: they read as a request to fix)
            prompt_text += "\n\n" + str(payload["agent_rules"]).strip()
        prompt_file.write_text(prompt_text, encoding="utf-8")

        agent = AgentConfig(
            name=agent_cfg.get("name", payload.get("agent_name", "agent")),
            command=agent_cfg["command"],
            args=tuple(agent_cfg.get("args") or ()) + tuple(session_extra),
            prompt_via=agent_cfg.get("prompt_via", "stdin"),
            workdir=agent_cfg.get("workdir"),
            sandbox_by_mode={mode: agent_cfg.get("sandbox", "")},
            extra_args_by_mode={},
            timeout_seconds=agent_cfg.get("timeout_seconds"),
            message_file=bool(agent_cfg.get("message_file", False)),
            env={str(k): str(v) for k, v in (agent_cfg.get("env") or {}).items()},
            output_file=agent_cfg.get("output_file"),
            require_nonempty_output=bool(agent_cfg.get("require_nonempty_output", False)),
            prompt_content=agent_cfg.get("prompt_content", "full"),
        )
        context = AgentContext(
            repo=workdir,
            mode=mode,
            plan_id=str(payload.get("plan_id", "")),
            job_id=str(payload.get("job_id", "")),
            prompt_file=str(prompt_file),
            message_file=str(job_dir / "agent-message.txt"),
            log_file=str(job_dir / "agent.log"),
            plan_file=str(payload.get("plan_file", "")),
            sandbox=agent_cfg.get("sandbox", ""),
        )

        # -- 4. run the agent ---------------------------------------------
        # every process the agent starts carries the job marker, so none can outlive the job; the
        # marker is unique to this run, so ending it never touches another run of the same job id
        sweep["token"] = f"{payload.get('plan_id')}:{payload.get('job_id')}:{uuid.uuid4().hex}"
        sweep["roots"] = [own_space or workdir]
        if worker_cfg.get("remove_job_containers", True):
            sweep["containers"] = job_sweep.running_containers()
        job_env = {job_sweep.MARKER: sweep["token"]}
        if result.get("scratch"):
            temp = str(Path(result["scratch"], "tmp"))
            job_env.update(TMPDIR=temp, TMP=temp, TEMP=temp, TESSALLITE_BOT_SCRATCH=result["scratch"])
        run = run_agent(agent, context, cwd=workdir, env=job_env,
                        grace_seconds=float(worker_cfg.get("job_process_grace_seconds", 10.0)),
                        paused=_test_wait(workdir))
        if run.paused_seconds:
            result["test_wait_seconds"] = round(run.paused_seconds)
        result["cleanup"] = _end_job_processes(sweep, worker_cfg)
        record(["<agent>", agent.name], run.exit_code, run.stderr[-2000:])

        # the agent's own output artefact (e.g. a review findings file)
        output_file = agent_cfg.get("output_file")
        if output_file:
            artifact_path = job_dir / output_file
            body = run.message if run.message else ""
            artifact_path.write_text(body, encoding="utf-8")
            result["output_artifact"] = str(artifact_path)
            result["artifacts"].append(str(artifact_path))
            if agent_cfg.get("require_nonempty_output") and not body.strip():
                result["state"] = "BLOCKED"
                result["error"] = (
                    "the agent produced no output; an empty result is not an approval "
                    "or a completed review"
                ) + _last_said(run)
                result["finished_utc"] = _now()
                return result

        # -- 5. collect the truth -----------------------------------------
        code, end_sha = _git(workdir, "rev-parse", "HEAD")
        record(["git", "-C", workdir, "rev-parse", "HEAD"], code, end_sha)
        result["end_sha"] = end_sha if code == 0 else None

        code, status = _git(workdir, "status", "--porcelain")
        record(["git", "-C", workdir, "status", "--porcelain"], code, status)
        result["changed_paths"] = [line[3:] for line in status.splitlines() if line.strip()]

        if output_file:
            # what the review was asked to look at (commit ids in the job's own
            # wording, resolved here when this checkout has them) and the
            # checkout it ran in; the two need not be the same
            result["review_target"] = {
                "requested": _requested_revisions(
                    repo, payload.get("instructions") or payload.get("prompt", "")
                ),
                "checkout_start": result.get("start_sha"),
                "checkout_end": result.get("end_sha"),
            }

        # -- 5b. policy comparison (spec §7 Git ownership) -------------------
        branches_after = _branch_state(repo)
        policy = result["policy"]
        policy["branches_after"] = branches_after
        created = sorted(set(branches_after) - set(branches_before))
        deleted = sorted(set(branches_before) - set(branches_after))
        moved = sorted(
            name
            for name in set(branches_before) & set(branches_after)
            if branches_before[name] != branches_after[name]
        )
        policy["created_branches"] = created
        policy["deleted_branches"] = deleted
        policy["moved_branches"] = moved
        protected_changed = sorted(
            name for name in set(moved) | set(created) | set(deleted) if is_protected(name, protected)
        )
        policy["protected_changed"] = protected_changed

        remotes_after = _remote_refs(repo)
        if remotes_before and remotes_after:
            pushed = sorted(
                name
                for name in set(remotes_after)
                if remotes_before.get(name) != remotes_after.get(name)
            )
        else:
            pushed = []   # a failed lookup is unknown, never "every branch moved"
            policy["pushed_refs_unknown"] = True
        policy["pushed_refs"] = pushed
        # only pushes this job made can be its violation; others' pushes during a long
        # review or fix are not
        pushed_by_job = [b for b in pushed if _made_by_job(workdir, remotes_after.get(b), result.get("start_sha"))]
        policy["pushed_by_job"] = pushed_by_job

        mode_allows_branch_creation = bool(payload.get("mode_allows_branch_creation"))

        tree_after = tree_snapshot(workdir, snapshot_index)
        files_changed = (
            _tree_changes(workdir, tree_before, tree_after)
            if tree_before and tree_after and tree_before != tree_after
            else []
        )
        policy["files_changed"] = files_changed
        snapshot_index.unlink(missing_ok=True)

        violations: list[str] = []
        if not writes and (files_changed or (tree_before and tree_after and tree_before != tree_after)):
            policy["read_only_violation"] = True
            violations.append(
                "a read-only job changed files in the checkout: "
                + (", ".join(files_changed[:20]) or "(contents changed)")
            )
        if not writes and (created or moved or deleted):
            policy["read_only_violation"] = True
            violations.append(
                "a read-only job modified the checkout"
                + (f" (branches created: {', '.join(created)})" if created else "")
                + (f" (branches moved: {', '.join(moved)})" if moved else "")
                + (f" (branches deleted: {', '.join(deleted)})" if deleted else "")
            )
        unauthorised = [b for b in created if b != wanted_branch]
        if writes and not mode_allows_branch_creation and unauthorised:
            violations.append(
                "the agent created branch(es) without authorisation: " + ", ".join(unauthorised)
            )
        protected_violations = [
            b
            for b in protected_changed
            if b in deleted
            or b != wanted_branch
            or not protected_write_allowed(b, protected, allowed_protected, mode_allows_main)
        ]
        if writes and protected_violations:
            violations.append(
                "the agent wrote to protected branch(es): " + ", ".join(protected_violations)
            )
        pushed_protected = [
            b
            for b in pushed_by_job
            if is_protected(b, protected)
            and not (
                writes
                and b == wanted_branch
                and protected_write_allowed(b, protected, allowed_protected, mode_allows_main)
            )
        ]
        if pushed_protected:
            violations.append(
                "a protected branch changed on the remote during the job: "
                + ", ".join(pushed_protected)
            )
        if violations:
            policy["violations"] = violations
            result["state"] = "BLOCKED"
            result["error"] = "; ".join(violations)
            result["finished_utc"] = _now()
            return result
        policy["violations"] = []

        result["agent_exit_code"] = run.exit_code
        result["agent_message_path"] = context.message_file
        result["agent_message"] = run.message[:8000]
        if run.timed_out:
            result["state"] = "FAILED"
            result["error"] = "agent timed out"
        elif run.exit_code != 0:
            result["state"] = "FAILED"
            result["error"] = f"agent exited with code {run.exit_code}" + _last_said(run)
        else:
            result["state"] = "DONE"
        unpushed = (result["state"] == "DONE" and bool(wanted_branch)
                    and wanted_branch not in (result.get("policy") or {}).get("pushed_by_job", []))
        if (result["state"] == "FAILED" or unpushed) and writes and use_worktree:
            # kept for the next attempt (a failure, or a fixer that stopped before pushing, for
            # example to ask a question); the loop decides whether to hand it on
            result["wip"] = save_wip(workdir, result.get("start_sha"), job_dir,
                                     int(worker_cfg.get("wip_patch_max_bytes", 5_000_000)), _seeded(payload, result))
        result["finished_utc"] = _now()
        return result
    except Exception as exc:  # pragma: no cover - defensive
        result["state"] = "FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["finished_utc"] = _now()
        return result
    finally:
        if sweep.get("token") and "cleanup" not in result:
            # the agent did not end normally (an error, or Stop): its processes still go
            result["cleanup"] = _end_job_processes(sweep, worker_cfg)
        _release_lock(handle)
        # a finished job's worktree is removed, never by force: git refuses to remove one
        # with uncommitted or untracked changes.  A failed or blocked job's worktree goes as well
        # (owner, 21 Nov 2026: delete the worktrees so the disk does not run out): a writing job's
        # work is saved in wip.patch first, a read-only job has none; kept only when saving failed.
        ended = result.get("state") in ("FAILED", "BLOCKED")
        writing = bool(payload.get("writes"))
        if (ended and writing and "wip" not in result and result.get("worktree")
                and Path(result["worktree"]).is_dir()):
            result["wip"] = save_wip(result["worktree"], result.get("start_sha"), job_dir,
                                     int(worker_cfg.get("wip_patch_max_bytes", 5_000_000)), _seeded(payload, result))
        saved = "wip" in result and not (result.get("wip") or {}).get("error")
        removable = result.get("state") == "DONE" or (ended and (saved or not writing))
        if payload.get("cleanup_worktree") and result.get("worktree") and removable:
            force = ["--force"] if ended else []
            code, out = _git(repo, "worktree", "remove", *force, result["worktree"])
            released = bool(force)
            if code != 0 and not force and DIRTY_REFUSAL in out:
                # the job pushed its work; what git refuses over is left over beyond the last commit
                # (test output, uncommitted edits): saved to the job folder, then the worktree goes
                head = _git(result["worktree"], "rev-parse", "HEAD")[1].strip()
                kept = save_wip(result["worktree"], head, job_dir,
                                int(worker_cfg.get("wip_patch_max_bytes", 5_000_000)))
                if kept is not None:
                    result["leftover_wip"] = kept
                if not (kept or {}).get("error"):
                    code, out = _git(repo, "worktree", "remove", "--force", result["worktree"])
                    released = True
            if code != 0:
                # files a test container wrote as root stop git from deleting the folder, and git
                # then keeps its record: the folder goes through the cleanup image
                leftover = job_sweep.remove_left_worktree(repo, result["worktree"],
                                                          str(worker_cfg.get("leftover_cleanup_image") or ""),
                                                          released=released or DELETE_FAILURE in out)
                code = 0 if leftover["removed"] else code
                if leftover.get("error"):
                    out = f"{out}\n{leftover['error']}"
            result["worktree_removed"] = code == 0
            if code != 0:
                result["worktree_kept"] = out[-500:]
        if result.get("scratch"):
            # scratch is never work: it goes whatever the outcome
            gone = job_sweep.remove_scratch(result["scratch"], str(worker_cfg.get("leftover_cleanup_image") or ""))
            result["scratch_removed"] = gone["removed"]
            if gone.get("error"):
                result["scratch_kept"] = gone["error"]


def _write_result(result: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="tessallite-bot worker runner")
    parser.add_argument("--payload", required=True, help="path to the job payload JSON")
    parser.add_argument("--job-dir", default=None, help="directory for logs and results")
    args = parser.parse_args(argv)

    payload_path = Path(args.payload).expanduser()
    if not payload_path.is_absolute():
        payload_path = (Path.cwd() / payload_path).resolve()
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    job_dir = Path(args.job_dir).expanduser() if args.job_dir else payload_path.parent
    job_dir = job_dir.resolve()

    # Stop sends TERM to the worker's group: end through `finally`, so the job's processes go too
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    result = execute_job(payload, job_dir)
    result_file = job_dir / (payload.get("worker", {}).get("result_file") or "result.json")
    _write_result(result, result_file)
    return 0 if result["state"] in {"DONE", "QUEUED", "BLOCKED"} else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
