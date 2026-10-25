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
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # package import when run as ``python -m tessallite_bot.worker``
    from .agents import run_agent
    from .models import AgentConfig, AgentContext
except ImportError:  # direct execution from a copied directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from agents import run_agent  # type: ignore
    from models import AgentConfig, AgentContext  # type: ignore

__all__ = ["main", "execute_job"]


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
        if wanted_branch:
            if branch != wanted_branch:
                result["state"] = "BLOCKED"
                result["error"] = (
                    f"checked-out branch {branch!r} is not the branch named in the plan "
                    f"({wanted_branch!r}); refusing to switch or continue silently"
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
        worktree_root = payload.get("worktree_root")
        create_worktree = bool(payload.get("create_worktree"))
        if create_worktree and worktree_root:
            workdir = str(
                Path(worktree_root).expanduser() / f"{payload.get('plan_id')}_{payload.get('job_id')}"
            )
            ref = wanted_branch or sha
            code, wt_out = _git(repo, "worktree", "add", "--detach", workdir, ref)
            record(["git", "-C", repo, "worktree", "add", "--detach", workdir, ref], code, wt_out)
            if code != 0:
                result["state"] = "BLOCKED"
                result["error"] = f"cannot create the dedicated worktree: {wt_out}"
                return result
            result["worktree"] = workdir
            code, wt_sha = _git(workdir, "rev-parse", "HEAD")
            record(["git", "-C", workdir, "rev-parse", "HEAD"], code, wt_sha)
            result["start_sha"] = wt_sha if code == 0 else result["start_sha"]

        # -- 3. prompt -----------------------------------------------------
        prompt_file = job_dir / "prompt.txt"
        prompt_content = agent_cfg.get("prompt_content", "full")
        if prompt_content == "task":
            # the user's exact assigned wording, without the surrounding plan
            prompt_text = payload.get("instructions") or payload.get("prompt", "")
        else:
            prompt_text = payload.get("prompt", "")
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
        run = run_agent(agent, context, cwd=workdir)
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

        code, status = _git(workdir, "status", "--porcelain")
        record(["git", "-C", workdir, "status", "--porcelain"], code, status)
        result["changed_paths"] = [line[3:] for line in status.splitlines() if line.strip()]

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
        result["finished_utc"] = _now()
        return result
    except Exception as exc:  # pragma: no cover - defensive
        result["state"] = "FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["finished_utc"] = _now()
        return result
    finally:
        _release_lock(handle)
        if payload.get("cleanup_worktree") and result.get("worktree"):
            _git(result["worktree"], "worktree", "remove", "--force", result["worktree"])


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

    result = execute_job(payload, job_dir)
    result_file = job_dir / (payload.get("worker", {}).get("result_file") or "result.json")
    _write_result(result, result_file)
    return 0 if result["state"] in {"DONE", "QUEUED", "BLOCKED"} else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
