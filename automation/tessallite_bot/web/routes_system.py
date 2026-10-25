"""FastAPI routes for system status, configuration management, and diagnostics."""

from __future__ import annotations

import os
import platform
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..config import ConfigError, load_config
from ..coordinator import Coordinator

router = APIRouter(prefix="/api", tags=["system"])


class UpdateConfigRequest(BaseModel):
    config_toml: str


@router.get("/system")
def get_system_status(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    cfg = coordinator.config
    machines_summary = {}
    for name, m in cfg.machines.items():
        machines_summary[name] = {
            "enabled": m.enabled,
            "ssh": m.ssh,
            "ssh_user": m.ssh_user,
            "repo": m.repo,
            "agents": list(m.agents),
            "gpt": m.gpt,
            "local": m.local,
        }

    return {
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "python_version": sys.version.split()[0],
        "config_source": str(cfg.source),
        "database": str(cfg.paths.database),
        "plans_dir": str(cfg.paths.plans_dir),
        "local_work_dir": str(cfg.paths.local_work_dir),
        "machines": machines_summary,
        "agents": list(cfg.agents.keys()),
        "modes": list(cfg.modes.keys()),
        "planner_agent": cfg.planner.agent,
        "templates": workflow_templates(cfg),
        "background_tick": cfg.web.background_tick,
    }


def workflow_templates(cfg: Config) -> list[dict[str, str]]:
    """The Compose-tab workflow snippets, built from the *configured* estate.

    The console must not carry site facts of its own: the machine names, the
    agents and the branches come from the configuration file.
    """
    enabled = [m for m in cfg.machines.values() if m.enabled] or list(cfg.machines.values())
    first = enabled[0].name if enabled else "the configured host"
    second = enabled[1].name if len(enabled) > 1 else first
    first_agents = ", ".join(enabled[0].agents) if enabled and enabled[0].agents else "the agent"
    second_agents = ", ".join(enabled[1].agents) if len(enabled) > 1 and enabled[1].agents else "the agent"
    planner = cfg.planner.agent

    return [
        {
            "id": "read_issues",
            "label": "Retrieve & Report Issues (Read Mode)",
            "content": (
                f"On {first} use {first_agents} in read mode to list all open issues and "
                "summarize their findings. Do not create branches or commit code."
            ),
        },
        {
            "id": "code_branch",
            "label": "Branch Feature Implementation (Code Mode)",
            "content": (
                f"On {first}, check out the branch named in this plan in code mode. Implement "
                "the necessary fixes with full tests, verify the tests pass, and report the "
                "modified files. Do not push unless this plan says so."
            ),
        },
        {
            "id": "gpt_review",
            "label": "GPT Review & Verification Pass",
            "content": (
                "Review the git diff on the branch named in this plan using GPT. Report all "
                "findings, warnings, and unhandled conditions. Do not fix or merge anything."
            ),
        },
        {
            "id": "multi_machine",
            "label": "Parallel Multi-Machine Execution",
            "content": (
                f"On {first} use {first_agents} in read mode to inspect the issues assigned to "
                f"{first}. On {second} use {second_agents} in read mode to inspect the issues "
                f"assigned to {second}. Summarize both reports without writes. The planner "
                f"agent is {planner}."
            ),
        },
    ]


@router.get("/agents")
def get_agents(request: Request) -> dict[str, Any]:
    """The agent ("bot") registry: every configured agent and where it runs.

    This is one of the five operational domains of the console (spec §1.2):
    the installed coding-agent CLIs available for dispatch.
    """
    coordinator: Coordinator = request.app.state.coordinator
    cfg = coordinator.config
    planner_agent = cfg.planner.agent

    agents: list[dict[str, Any]] = []
    for name, agent in sorted(cfg.agents.items()):
        machines = [
            {
                "name": machine.name,
                "enabled": machine.enabled,
                "ssh": machine.ssh,
                "local": machine.local,
            }
            for machine in sorted(cfg.machines.values(), key=lambda m: m.name)
            if name in machine.agents
        ]
        agents.append(
            {
                "name": name,
                "command": agent.command,
                "args": list(agent.args),
                "prompt_via": agent.prompt_via,
                "prompt_content": agent.prompt_content,
                "timeout_seconds": agent.timeout_seconds,
                "message_file": agent.message_file,
                "output_file": agent.output_file,
                "require_nonempty_output": agent.require_nonempty_output,
                "sandbox_by_mode": dict(agent.sandbox_by_mode),
                "is_planner": name == planner_agent,
                "machines": machines,
                "machine_count": len(machines),
            }
        )

    return {
        "planner_agent": planner_agent,
        "agents": agents,
        "count": len(agents),
    }


@router.get("/config")
def get_config(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    cfg = coordinator.config
    raw_text = ""
    if cfg.source.is_file():
        try:
            raw_text = cfg.source.read_text(encoding="utf-8")
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Cannot read config: {exc}") from None

    parsed: dict[str, Any] = {
        "git": {
            "repository": cfg.git.repository,
            "remote_url": cfg.git.remote_url,
            "allowed_remotes": list(cfg.git.allowed_remotes),
            "fetch_before_run": cfg.git.fetch_before_run,
            "allow_dirty_worktree": cfg.git.allow_dirty_worktree,
        },
        "planner": {
            "agent": cfg.planner.agent,
            "system_prompt": cfg.planner.system_prompt,
            "max_passes": cfg.planner.max_passes,
            "timeout_seconds": cfg.planner.timeout_seconds,
            "extra_instructions": cfg.planner.extra_instructions,
        },
        "worker": {
            "governing_files": list(cfg.worker.governing_files),
            "extra_instructions": cfg.worker.extra_instructions,
            "include_full_plan": cfg.worker.include_full_plan,
            "verify_remote_before_run": cfg.worker.verify_remote_before_run,
            "require_clean_worktree": cfg.worker.require_clean_worktree,
            "lock_wait_seconds": cfg.worker.lock_wait_seconds,
            "protected_branches": list(cfg.worker.protected_branches),
            "detect_foreign_agents": cfg.worker.detect_foreign_agents,
            "block_on_foreign_agent": cfg.worker.block_on_foreign_agent,
        },
        "dispatch": {
            "poll_interval_seconds": cfg.dispatch.poll_interval_seconds,
            "max_jobs_per_machine": cfg.dispatch.max_jobs_per_machine,
            "ssh_connect_timeout": cfg.dispatch.ssh_connect_timeout,
            "remote_command_timeout": cfg.dispatch.remote_command_timeout,
            "result_poll_seconds": cfg.dispatch.result_poll_seconds,
        },
        "validation": {
            "allowed_modes": list(cfg.validation.allowed_modes),
            "require_branch_in_plan": cfg.validation.require_branch_in_plan,
            "require_plan_mentions_machine": cfg.validation.require_plan_mentions_machine,
            "max_jobs_per_plan": cfg.validation.max_jobs_per_plan,
            "plan_id_prefix": cfg.validation.plan_id_prefix,
        },
        "web": {
            "host": cfg.web.host,
            "port": cfg.web.port,
            "token": cfg.web.token,
            "cors_origins": list(cfg.web.cors_origins),
        },
        "machines": {
            name: {
                "name": m.name,
                "enabled": m.enabled,
                "ssh": m.ssh,
                "ssh_user": m.ssh_user,
                "repo": m.repo,
                "worktree_root": m.worktree_root,
                "create_worktree": m.create_worktree,
                "cleanup_worktree": m.cleanup_worktree,
                "agents": list(m.agents),
                "gpt": m.gpt,
                "python": m.python,
                "remote_state_dir": m.remote_state_dir,
                "local": m.local,
            }
            for name, m in cfg.machines.items()
        },
        "agents": {
            name: {
                "name": a.name,
                "command": a.command,
                "args": list(a.args),
                "prompt_via": a.prompt_via,
                "workdir": a.workdir,
                "sandbox_by_mode": a.sandbox_by_mode,
                "extra_args_by_mode": {k: list(v) for k, v in a.extra_args_by_mode.items()},
                "timeout_seconds": a.timeout_seconds,
                "message_file": a.message_file,
                "output_file": a.output_file,
                "require_nonempty_output": a.require_nonempty_output,
                "prompt_content": a.prompt_content,
            }
            for name, a in cfg.agents.items()
        },
        "modes": {
            name: {
                "name": m.name,
                "writes": m.writes,
                "allows_branch_creation": m.allows_branch_creation,
                "allows_main": m.allows_main,
                "requires_named_branch": m.requires_named_branch,
            }
            for name, m in cfg.modes.items()
        },
        "aliases": dict(cfg.aliases),
    }

    return {
        "source": str(cfg.source),
        "raw_toml": raw_text,
        "parsed": parsed,
    }


@router.put("/config")
def update_config(payload: UpdateConfigRequest, request: Request) -> dict[str, Any]:
    raw_toml = payload.config_toml.strip()
    if not raw_toml:
        raise HTTPException(status_code=400, detail="Configuration TOML cannot be empty")

    coordinator: Coordinator = request.app.state.coordinator
    current_source = coordinator.config.source

    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8") as tf:
        tf.write(raw_toml)
        temp_path = Path(tf.name)

    try:
        new_config = load_config(temp_path)
    except ConfigError as exc:
        if temp_path.is_file():
            temp_path.unlink()
        raise HTTPException(status_code=400, detail=f"Configuration validation failed: {exc}") from None
    finally:
        if temp_path.is_file():
            temp_path.unlink()

    backup_name = None
    if current_source.is_file():
        backups_dir = coordinator.config.paths.state_root / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_file = backups_dir / f"config_{now_str}.toml"
        try:
            backup_file.write_text(current_source.read_text(encoding="utf-8"), encoding="utf-8")
            backup_name = str(backup_file)
        except OSError:
            pass

    try:
        current_source.parent.mkdir(parents=True, exist_ok=True)
        previous_text = current_source.read_text(encoding="utf-8") if current_source.is_file() else ""
        current_source.write_text(raw_toml, encoding="utf-8")
        try:
            reloaded = load_config(current_source)
        except Exception:
            # roll back: a rejected write must not leave a broken file behind
            current_source.write_text(previous_text, encoding="utf-8")
            raise
        coordinator.config = reloaded
        request.app.state.coordinator = coordinator
        request.app.state.config = reloaded
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to write configuration: {exc}") from None

    return {
        "success": True,
        "message": "Configuration successfully validated, saved, and reloaded.",
        "backup": backup_name,
    }


class RestoreBackupRequest(BaseModel):
    backup_file: str


@router.get("/config/backups")
def list_config_backups(request: Request) -> list[dict[str, Any]]:
    coordinator: Coordinator = request.app.state.coordinator
    backups_dir = coordinator.config.paths.state_root / "backups"
    if not backups_dir.is_dir():
        return []
    backups = []
    for f in sorted(backups_dir.glob("config_*.toml"), reverse=True):
        try:
            stat = f.stat()
            backups.append({
                "path": str(f),
                "filename": f.name,
                "size_bytes": stat.st_size,
                "modified_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
            })
        except OSError:
            continue
    return backups


@router.post("/config/backups/restore")
def restore_config_backup(payload: RestoreBackupRequest, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    backups_dir = coordinator.config.paths.state_root / "backups"
    try:
        backup_path = Path(payload.backup_file).resolve()
        backups_root = backups_dir.resolve()
    except OSError:
        raise HTTPException(status_code=400, detail="Invalid backup path") from None

    # only files that the coordinator itself wrote may be restored
    if backups_root not in backup_path.parents or not backup_path.is_file():
        raise HTTPException(status_code=404, detail="Backup file not found")

    try:
        content = backup_path.read_text(encoding="utf-8")
        temp_file = coordinator.config.paths.state_root / "temp_restore.toml"
        temp_file.write_text(content, encoding="utf-8")
        try:
            load_config(temp_file)
        finally:
            if temp_file.is_file():
                temp_file.unlink()

        # keep a copy of what is being replaced
        source = coordinator.config.source
        if source.is_file():
            backups_dir.mkdir(parents=True, exist_ok=True)
            now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            (backups_dir / f"config_{now_str}_prerestore.toml").write_text(
                source.read_text(encoding="utf-8"), encoding="utf-8"
            )

        source.write_text(content, encoding="utf-8")
        coordinator.config = load_config(source)
        request.app.state.coordinator = coordinator
        request.app.state.config = coordinator.config
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to restore backup: {exc}") from None

    return {"success": True, "message": f"Successfully restored configuration from {backup_path.name}"}


def _probe_machine(coordinator: Coordinator, machine) -> dict[str, Any]:
    """Run the diagnostics probe on one machine.

    The command uses the machine's own configured python and the configured
    agent binaries, so the probe answers "can this host really run the agents
    this plan may assign to it?".
    """
    agent_probes = []
    binaries = []
    for agent_name in machine.agents:
        agent_cfg = coordinator.config.agents.get(agent_name)
        cmd_target = agent_cfg.command if agent_cfg else agent_name
        binaries.append(Path(cmd_target).name)
        agent_probes.append(f"(command -v {cmd_target} >/dev/null 2>&1 || test -x {cmd_target})")
    agent_cmds = " && ".join(agent_probes) if agent_probes else "true"
    # the probe also reports agents that are already running on the host
    pattern = "|".join(b for b in binaries if b)
    running = (
        f"ps -eo pid,etimes,args | grep -E '{pattern}' | grep -v grep || true"
        if pattern
        else "true"
    )
    check_cmd = (
        f"uname -a && {machine.python} --version && {agent_cmds} && "
        f"echo '--- agents running on this host ---' && {running}"
    )
    code, stdout, stderr = coordinator._run_remote(machine, check_cmd, timeout=10)
    return {
        "enabled": True,
        "success": code == 0,
        "exit_code": code,
        "stdout": stdout.strip(),
        "stderr": stderr.strip(),
    }


@router.post("/machines/test-all")
def test_all_machines(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    results = {}
    for name, machine in coordinator.config.machines.items():
        if not machine.enabled:
            results[name] = {"enabled": False, "success": False, "message": "Disabled in configuration"}
            continue
        results[name] = _probe_machine(coordinator, machine)
    return {"results": results}


@router.post("/machines/{machine_name}/test")
def test_machine_connectivity(machine_name: str, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    try:
        machine = coordinator.config.machine(machine_name)
    except ConfigError:
        raise HTTPException(status_code=404, detail=f"Machine {machine_name!r} is not configured") from None

    if not machine.enabled:
        return {
            "machine": machine_name,
            "enabled": False,
            "success": False,
            "message": "Machine is disabled in configuration.",
        }

    probe = _probe_machine(coordinator, machine)
    return {"machine": machine_name, **probe}


@router.post("/coordinator/tick")
def trigger_coordinator_tick(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    dispatched = coordinator.tick()
    return {"tick_success": True, "dispatched_or_updated": dispatched}
