"""FastAPI routes for system status, configuration management, and diagnostics."""

from __future__ import annotations

import platform
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import config_store, saved_plans, service_state
from ..config import Config, ConfigError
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
            "local": m.local,
            "capabilities": list(m.capabilities),
            "max_jobs": cfg.machine_capacity(m),
            "checkouts": {r: cfg.checkout(m, r) for r in cfg.repositories if cfg.checkout(m, r)},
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
        "repositories": sorted(cfg.repositories),
        "utc": datetime.now(timezone.utc).isoformat(),
    }


def workflow_templates(cfg: Config) -> list[dict[str, str]]:
    """The quick snippets, from ``data/plan_templates.toml`` filled with the configured estate.

    Neither the wording nor any site fact lives in the code: the text is content
    and the machine names, agents and planner come from the configuration file.
    """
    enabled = [m for m in cfg.machines.values() if m.enabled] or list(cfg.machines.values())
    first = enabled[0] if enabled else None
    second = enabled[1] if len(enabled) > 1 else first
    values = {
        "first_machine": first.name if first else "the configured host",
        "first_agents": ", ".join(first.agents) if first and first.agents else "the agent",
        "second_machine": second.name if second else "the configured host",
        "second_agents": ", ".join(second.agents) if second and second.agents else "the agent",
        "planner": cfg.planner.agent,
    }
    snippets = saved_plans.data().get("snippets") or {}
    return [
        {"id": key, "label": str(body.get("label", key)), "content": str(body.get("text", "")).format_map(values)}
        for key, body in snippets.items()
    ]


class ServiceRequest(BaseModel):
    action: str            # "drain" or "resume"
    mode: str | None = None   # with drain: "restart" or "pause"


@router.get("/service")
def get_service(request: Request) -> dict[str, Any]:
    """Drain or pause state, the code running and in the checkout, and the work under way."""
    return service_state.status(request.app.state.coordinator, request.app.state.loop)


@router.post("/service")
def post_service(body: ServiceRequest, request: Request) -> dict[str, Any]:
    """A clean stop (drain, then restart or stay paused) or a resume; nothing is killed."""
    coordinator: Coordinator = request.app.state.coordinator
    try:
        service_state.apply(coordinator, body.action, body.mode, by="web")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return service_state.status(coordinator, request.app.state.loop)


@router.get("/agents")
def get_agents(request: Request) -> dict[str, Any]:
    """The agent ("bot") registry: every configured agent and where it runs."""
    return agent_registry(request.app.state.coordinator.config)


def agent_registry(cfg: Config) -> dict[str, Any]:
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
            # the token is a secret: say whether one is set, never what it is
            "token_set": bool(cfg.web.token),
            "token_env": cfg.web.token_env,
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
                "python": m.python,
                "remote_state_dir": m.remote_state_dir,
                "local": m.local,
                "capabilities": list(m.capabilities),
                "max_jobs": m.max_jobs,
                "checkouts": dict(m.checkouts),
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
        "repositories": {
            name: {
                "description": r.description,
                "default": r.default,
                "remote_url": r.remote_url,
                "allowed_remotes": list(r.allowed_remotes),
                "protected_branches": list(r.protected_branches),
                "allow_protected_writes": list(r.allow_protected_writes),
                "base_branch": r.base_branch,
                "branch_pattern": r.branch_pattern,
            }
            for name, r in cfg.repositories.items()
        },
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
    try:
        outcome = config_store.save_text(coordinator, raw_toml + "\n", "raw")
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=f"Configuration validation failed: {exc}") from None
    return {
        "success": True,
        "message": "Configuration successfully validated, saved, and reloaded.",
        "backup": outcome["backup"],
    }


class RestoreBackupRequest(BaseModel):
    backup_file: str


@router.get("/config/backups")
def list_config_backups(request: Request) -> list[dict[str, Any]]:
    coordinator: Coordinator = request.app.state.coordinator
    backups_dir = config_store.backups_dir(coordinator.config)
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
    backups_dir = config_store.backups_dir(coordinator.config)
    try:
        backup_path = Path(payload.backup_file).resolve()
        backups_root = backups_dir.resolve()
    except OSError:
        raise HTTPException(status_code=400, detail="Invalid backup path") from None

    # only files that the coordinator itself wrote may be restored
    if backups_root not in backup_path.parents or not backup_path.is_file():
        raise HTTPException(status_code=404, detail="Backup file not found")

    try:
        # the file being replaced is itself backed up by save_text
        config_store.save_text(coordinator, backup_path.read_text(encoding="utf-8"), "prerestore")
    except (ConfigError, OSError) as exc:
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

