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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # package import when run as ``python -m tessallite_bot.worker``
    from . import job_sweep
    from .agents import run_agent
    from .branches import is_protected, protected_set, protected_write_allowed
    from .models import AgentConfig, AgentContext, validate_output_file, validate_result_file
    from .wip_carry import apply_resume, save_wip, tree_snapshot
except ImportError:  # direct execution from a copied directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import job_sweep  # type: ignore
    from agents import run_agent  # type: ignore
    from branches import is_protected, protected_set, protected_write_allowed  # type: ignore
    from models import AgentConfig, AgentContext, validate_output_file, validate_result_file  # type: ignore
    from wip_carry import apply_resume, save_wip, tree_snapshot  # type: ignore

__all__ = ["main", "execute_job"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git(repo: str, *args: str, check: bool = False, unblock_term: bool = False) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", "-C", repo, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        # Allocation defers TERM in the worker until ownership is recorded.
        # Git and its hooks must still accept the verified dispatch's TERM.
        preexec_fn=(lambda: signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})) if unblock_term else None,
    )
    output = completed.stdout.decode("utf-8", "replace").strip()
    if check and completed.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {output}")
    return completed.returncode, output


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
    """A pushed commit is this job's own when it exists in the job's checkout and grows from
    the job's start: someone else's push during the job was never fetched here."""
    if not sha or _git(repo, "cat-file", "-e", f"{sha}^{{commit}}")[0] != 0:
        return False
    return not start_sha or _git(repo, "merge-base", "--is-ancestor", start_sha, sha)[0] == 0


def _free_branch(repo: str, branch: str, keep: str, *, owned_worktree: str | None = None) -> tuple[bool, str]:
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
            if owned_worktree is not None and Path(path).resolve() != Path(owned_worktree).resolve():
                return False, f"branch {branch} is held by a foreign worktree: {path}"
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


def _resume_note(resume: dict[str, Any], report: dict[str, Any]) -> str:
    """The prompt note about an earlier attempt's work; the wording arrives in the payload."""
    template = resume.get("note_applied" if report.get("applied") else "note_unapplied") or ""
    values = {"plan": report.get("from_plan") or "", "reason": report.get("reason") or "",
              "files": ", ".join(report.get("files") or resume.get("files") or [])}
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


class WorkerStopped(BaseException):
    """A requested Stop must finish collecting evidence before the worker exits."""


def _stop_worker(*_: Any) -> None:
    # Further TERM signals must not interrupt saving work or writing the result.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise WorkerStopped()


def _capture_phase(job_dir: Path, phase: str = "capture") -> None:
    """Tell recovery that new Git children now belong to evidence capture."""
    temporary = job_dir / "worker-phase.json.tmp"
    temporary.write_text(json.dumps({**job_sweep.process_birth(os.getpid()), "phase": phase}))
    os.replace(temporary, job_dir / "worker-phase.json")


def execute_job(payload: dict[str, Any], job_dir: Path) -> dict[str, Any]:
    """Run the job described by ``payload`` and return the result document."""
    job_dir = Path(job_dir).expanduser().resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    _capture_phase(job_dir, "execute")

    machine = payload["machine"]
    mode = payload["mode"]
    repo = payload["repo"]
    git_cfg = payload.get("git") or {}
    worker_cfg = payload.get("worker") or {}
    agent_cfg = payload.get("agent") or {}
    validate_result_file(worker_cfg.get("result_file") or "result.json")
    validate_output_file(agent_cfg.get("output_file"), worker_cfg.get("result_file") or "result.json")
    writes = bool(payload.get("writes"))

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
        "attempt": int(payload.get("attempt", 0)),
        "dispatch_id": payload.get("dispatch_id"),
        "agent_started": False,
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
        mode_allows_main = bool(payload.get("mode_allows_main"))
        branch_policy = payload.get("branch_policy") or {}
        # fail closed: main is protected even when the payload carries no list
        protected = protected_set(
            worker_cfg.get("protected_branches"), branch_policy.get("protected")
        )
        allowed_protected = tuple(branch_policy.get("allow_protected_writes") or ())
        create_branch = bool(branch_policy.get("create_branch"))
        use_worktree = bool(payload.get("create_worktree")) and bool(payload.get("worktree_root"))
        if (payload.get("resume") or {}).get("required") and not (use_worktree and writes):
            result["state"] = "BLOCKED"
            result["error"] = "restoring unfinished work requires a dedicated writing worktree"
            return result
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
            if payload.get("attempt"):
                workdir += f"-attempt-{int(payload['attempt'])}"
            Path(workdir).parent.mkdir(parents=True, exist_ok=True)
            if create_branch:
                # a new branch, started from the configured base (or the current commit)
                base = branch_policy.get("base_ref") or sha
                if payload.get("attempt") and _git(repo, "show-ref", "--verify", f"refs/heads/{wanted_branch}")[0] == 0:
                    previous = payload.get("previous_attempt") or {}
                    previous_attempt = previous.get("attempt")
                    previous_path = base_space / f"{payload.get('plan_id')}_{payload.get('job_id')}"
                    if isinstance(previous_attempt, int) and previous_attempt > 0:
                        previous_path = Path(f"{previous_path}-attempt-{previous_attempt}")
                    tip = _git(repo, "rev-parse", f"refs/heads/{wanted_branch}")[1]
                    owned = (previous.get("plan_id") == payload.get("plan_id")
                             and previous.get("job_id") == payload.get("job_id")
                             and previous.get("machine") == machine
                             and previous.get("branch") == wanted_branch
                             and previous.get("end_sha") == tip
                             and isinstance(previous_attempt, int) and previous_attempt < int(payload["attempt"])
                             and Path(str(previous.get("worktree") or "")).resolve() == previous_path.resolve())
                    if not owned:
                        result["state"], result["error"] = "BLOCKED", "existing dynamic branch has no verified previous-attempt ownership"
                        return result
                    freed, why = _free_branch(repo, wanted_branch, workdir, owned_worktree=str(previous_path))
                    if not freed:
                        result["state"], result["error"] = "BLOCKED", why
                        return result
                    wt_args = ["worktree", "add", workdir, wanted_branch]
                else:
                    wt_args = ["worktree", "add", "-b", wanted_branch, workdir, base]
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
                wt_args = ["worktree", "add", "-B", wanted_branch, workdir, f"origin/{wanted_branch}"]
            else:
                wt_args = ["worktree", "add", "--detach", workdir, sha]
            # Git allocation and its ownership record form one Stop boundary.
            # A pending TERM is delivered only once terminal capture can identify
            # the worktree we actually created; failed allocation claims nothing.
            old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            try:
                existed = Path(workdir).exists()
                code, wt_out = _git(repo, *wt_args, unblock_term=True)
                _capture_phase(job_dir)
                allocation_code = code
                record(["git", "-C", repo, *wt_args], code, wt_out)
                # A checkout hook may be killed after Git has registered the
                # worktree. Claim only a newly allocated, registered path with
                # the branch we asked for, even when Git reports that failure.
                registered = _git(repo, "worktree", "list", "--porcelain")[1]
                actual_branch = _git(workdir, "branch", "--show-current")[1] if Path(workdir).is_dir() else None
                allocated = (not existed and f"worktree {Path(workdir).resolve()}\n" in registered
                             and actual_branch == (wanted_branch or ""))
                if code != 0 and not allocated:
                    result["state"] = "BLOCKED"
                    result["error"] = f"cannot create the dedicated worktree: {wt_out}"
                    return result
                result["worktree"] = workdir
                code, wt_sha = _git(workdir, "rev-parse", "HEAD")
                record(["git", "-C", workdir, "rev-parse", "HEAD"], code, wt_sha)
                result["start_sha"] = wt_sha if code == 0 else result["start_sha"]
                result["end_sha"] = result["start_sha"]
                result["branch"] = _git(workdir, "branch", "--show-current")[1]
                if allocation_code != 0:
                    result["state"] = "BLOCKED"
                    result["error"] = f"dedicated worktree checkout did not finish: {wt_out}"
                    return result
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
            _capture_phase(job_dir, "execute")

        # an earlier attempt's unfinished work, applied uncommitted on the same start commit
        resume = payload.get("resume") or None
        if resume and (resume.get("head") or {}).get("base_sha") == result.get("start_sha"):
            resume = resume["head"]
        if resume and use_worktree and writes:
            result["resume"] = apply_resume(workdir, result.get("start_sha"), resume, job_dir)
            if result["resume"]["applied"]:
                # Keep the cumulative snapshot rooted at the original base even
                # when this attempt starts at inherited, unpushed local commits.
                result["wip_base_sha"] = payload["resume"]["base_sha"]
            if resume.get("required") and not result["resume"]["applied"]:
                result["state"] = "BLOCKED"
                result["error"] = "unfinished work could not be restored: " + result["resume"].get("reason", "unknown error")
                return result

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

        # Clear outputs from direct/legacy invocations before writing current inputs.
        # output_file may itself be prompt.txt.
        (job_dir / "agent-message.txt").unlink(missing_ok=True)
        if agent_cfg.get("output_file"):
            (job_dir / agent_cfg["output_file"]).unlink(missing_ok=True)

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
        if result.get("resume"):
            prompt_text += "\n\n" + _resume_note(resume, result["resume"])
        prompt_file.write_text(prompt_text, encoding="utf-8")

        agent = AgentConfig(
            name=agent_cfg.get("name", payload.get("agent_name", "agent")),
            command=agent_cfg["command"],
            args=tuple(agent_cfg.get("args") or ()),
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
        # every process the agent starts carries the job marker, so none can outlive the job
        sweep["token"] = f"{payload.get('plan_id')}:{payload.get('job_id')}"
        sweep["roots"] = [own_space or workdir]
        if worker_cfg.get("remove_job_containers", True):
            sweep["containers"] = job_sweep.running_containers()
        result["agent_started"] = True
        run = run_agent(agent, context, cwd=workdir, env={job_sweep.MARKER: sweep["token"]})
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
                )
                result["finished_utc"] = _now()
                return result

        # -- 5. collect the truth -----------------------------------------
        code, end_sha = _git(workdir, "rev-parse", "HEAD")
        record(["git", "-C", workdir, "rev-parse", "HEAD"], code, end_sha)
        result["end_sha"] = end_sha if code == 0 else None
        result["branch"] = _git(workdir, "branch", "--show-current")[1]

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
            result["error"] = f"agent exited with code {run.exit_code}"
        else:
            result["state"] = "DONE"
        unpushed = (result["state"] == "DONE" and bool(wanted_branch)
                    and wanted_branch not in (result.get("policy") or {}).get("pushed_by_job", []))
        if (result["state"] == "FAILED" or unpushed) and writes and use_worktree:
            # kept for the next attempt (a failure, or a fixer that stopped before pushing, for
            # example to ask a question); the loop decides whether to hand it on
            result["wip"] = save_wip(workdir, result.get("wip_base_sha") or result.get("start_sha"), job_dir,
                                     int(worker_cfg.get("wip_patch_max_bytes", 5_000_000)))
        result["finished_utc"] = _now()
        return result
    except WorkerStopped:
        result["state"] = "STOPPED"
        result["error"] = "worker stopped at the owner's request"
        result["finished_utc"] = _now()
        return result
    except Exception as exc:  # pragma: no cover - defensive
        result["state"] = "FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["finished_utc"] = _now()
        return result
    finally:
        if signal.getsignal(signal.SIGTERM) is _stop_worker:
            # The execution has ended. A late Stop must not interrupt artifact
            # capture, worktree cleanup or the terminal result write in main.
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        _capture_phase(job_dir)
        if sweep.get("token") and "cleanup" not in result:
            # the agent did not end normally (an error, or Stop): its processes still go
            result["cleanup"] = _end_job_processes(sweep, worker_cfg)
        if result.get("state") in {"FAILED", "BLOCKED", "STOPPED"} and result.get("worktree") and writes:
            # Policy blocks, Stop and collection errors all preserve both work
            # and branch identity before cleanup can remove the worktree.
            code, end_sha = _git(workdir, "rev-parse", "HEAD")
            if code == 0:
                result["end_sha"] = end_sha
                result["branch"] = _git(workdir, "branch", "--show-current")[1]
            if "wip" not in result:
                try:
                    result["wip"] = save_wip(workdir, result.get("wip_base_sha") or result.get("start_sha"), job_dir,
                                             int(worker_cfg.get("wip_patch_max_bytes", 5_000_000)))
                except Exception as exc:
                    result["wip"] = {"error": f"unfinished work could not be saved: {exc}"}
        _release_lock(handle)
        # a finished job's worktree is removed, never by force: git refuses to remove one
        # with uncommitted or untracked changes.  A failed job's worktree goes as well once
        # its work is saved in wip.patch (or it had none); kept only when saving failed.
        saved = "wip" in result and not (result.get("wip") or {}).get("error")
        removable = result.get("state") == "DONE" or (result.get("state") in {"FAILED", "BLOCKED", "STOPPED"} and saved)
        if payload.get("cleanup_worktree") and result.get("worktree") and removable:
            force = ["--force"] if result.get("state") != "DONE" else []
            code, out = _git(repo, "worktree", "remove", *force, result["worktree"])
            if code != 0:
                # git drops its record first; files a container wrote as root can then stop the
                # rest, leaving a folder nothing would ever remove
                leftover = job_sweep.remove_orphaned_worktree(result["worktree"],
                                                              str(worker_cfg.get("leftover_cleanup_image") or ""))
                code = 0 if leftover["removed"] else code
                if leftover.get("error"):
                    out = f"{out}\n{leftover['error']}"
            result["worktree_removed"] = code == 0
            if code != 0:
                result["worktree_kept"] = out[-500:]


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

    # End verified Stop through `finally`, so work is captured before publication.
    signal.signal(signal.SIGTERM, _stop_worker)
    result = execute_job(payload, job_dir)
    result_file = job_dir / (payload.get("worker", {}).get("result_file") or "result.json")
    _write_result(result, result_file)
    return 0 if result["state"] in {"DONE", "QUEUED", "BLOCKED"} else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
