"""Configuration loading for tessallite_bot.

Every machine, host, repository, agent, binary path, flag template, policy and
timeout used by tessallite-bot is read from a TOML configuration file.  This module
deliberately contains **no** site-specific values: no host names, no
repository paths, no agent names, no default policies.  Anything the code
needs in order to act must be present in the configuration, otherwise the
loader raises :class:`ConfigError` and nothing is executed.

Configuration precedence for the file location:

1. explicit ``--config`` path given on the command line
2. ``TESSALLITE_BOT_CONFIG`` environment variable
3. ``$XDG_CONFIG_HOME/tessallite-bot/config.toml``
4. ``~/.config/tessallite-bot/config.toml``
"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .models import AgentConfig, ConfigError

__all__ = [
    "ConfigError",
    "AgentConfig",
    "DispatchConfig",
    "GitConfig",
    "MachineConfig",
    "ModeConfig",
    "PathsConfig",
    "PlannerConfig",
    "GptConfig",
    "ValidationConfig",
    "WorkerConfig",
    "WebConfig",
    "Config",
    "load_config",
]


# --------------------------------------------------------------------------
# section models
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ModeConfig:
    """A coarse task-boundary mode declared by the configuration."""

    name: str
    writes: bool
    allows_branch_creation: bool
    allows_main: bool
    requires_named_branch: bool


@dataclass(frozen=True)
class MachineConfig:
    """A worker host: how to reach it and what it can do."""

    name: str
    enabled: bool
    ssh: str | None
    ssh_user: str | None
    ssh_options: tuple[str, ...]
    repo: str | None
    worktree_root: str | None
    create_worktree: bool
    cleanup_worktree: bool
    agents: tuple[str, ...]
    gpt: bool
    python: str
    remote_state_dir: str
    local: bool


@dataclass(frozen=True)
class GitConfig:
    repository: str | None
    remote_url: str | None
    allowed_remotes: tuple[str, ...]
    fetch_before_run: bool
    allow_dirty_worktree: bool


@dataclass(frozen=True)
class PlannerConfig:
    agent: str
    system_prompt: str
    max_passes: int
    timeout_seconds: int
    extra_instructions: str
    follow_up_requires_dependency: bool = True


@dataclass(frozen=True)
class GptConfig:
    command: str
    args: tuple[str, ...]
    timeout_seconds: int
    prompt_via: str  # "arg" | "stdin" | "file"


@dataclass(frozen=True)
class WorkerConfig:
    """What the worker runner puts into the agent prompt, and how it works."""

    governing_files: tuple[str, ...]
    extra_instructions: str
    include_full_plan: bool
    verify_remote_before_run: bool
    require_clean_worktree: bool
    result_file: str
    lock_file: str
    lock_wait_seconds: float
    protected_branches: tuple[str, ...] = ("main",)
    detect_foreign_agents: bool = True
    block_on_foreign_agent: bool = False


@dataclass(frozen=True)
class DispatchConfig:
    poll_interval_seconds: float
    max_jobs_per_machine: int
    ssh_connect_timeout: int
    remote_command_timeout: int
    result_poll_seconds: float


@dataclass(frozen=True)
class ValidationConfig:
    allowed_modes: tuple[str, ...]
    require_branch_in_plan: bool
    require_plan_mentions_machine: bool
    max_jobs_per_plan: int
    plan_id_prefix: str


@dataclass(frozen=True)
class PathsConfig:
    state_root: Path
    database: Path
    plans_dir: Path
    local_work_dir: Path


@dataclass(frozen=True)
class WebConfig:
    host: str = "127.0.0.1"
    port: int = 8123
    token: str | None = None
    cors_origins: tuple[str, ...] = ("*",)
    background_tick: bool = True
    background_tick_interval_seconds: float = 5.0


@dataclass(frozen=True)
class Config:
    source: Path
    git: GitConfig
    planner: PlannerConfig
    gpt: GptConfig
    dispatch: DispatchConfig
    validation: ValidationConfig
    paths: PathsConfig
    worker: WorkerConfig
    agents: dict[str, AgentConfig]
    modes: dict[str, ModeConfig]
    machines: dict[str, MachineConfig]
    aliases: dict[str, str]
    web: WebConfig = field(default_factory=WebConfig)

    # -- lookups ----------------------------------------------------------
    def agent(self, name: str) -> AgentConfig:
        try:
            return self.agents[name]
        except KeyError:
            raise ConfigError(
                f"agent {name!r} is not configured "
                f"(configured agents: {', '.join(sorted(self.agents)) or 'none'})"
            ) from None

    def mode(self, name: str) -> ModeConfig:
        try:
            return self.modes[name]
        except KeyError:
            raise ConfigError(
                f"mode {name!r} is not configured "
                f"(configured modes: {', '.join(sorted(self.modes)) or 'none'})"
            ) from None

    def machine(self, name: str) -> MachineConfig:
        try:
            return self.machines[name]
        except KeyError:
            raise ConfigError(
                f"machine {name!r} is not configured "
                f"(configured machines: {', '.join(sorted(self.machines)) or 'none'})"
            ) from None

    def resolve_machine(self, name: str) -> MachineConfig:
        """Resolve an alias (e.g. ``machine 1``) to a configured machine."""
        key = name.strip()
        canonical = self.aliases.get(key) or self.aliases.get(key.lower())
        if canonical is None:
            # aliases may be declared with the machine name in any case
            for alias, target in self.aliases.items():
                if alias.lower() == key.lower():
                    canonical = target
                    break
        if canonical is not None:
            return self.machine(canonical)
        return self.machine(key)

    def enabled_machines(self) -> list[MachineConfig]:
        return [m for m in self.machines.values() if m.enabled]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _require(mapping: dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping:
        raise ConfigError(f"configuration section [{where}] is missing required key {key!r}")
    return mapping[key]


def _str(mapping: dict[str, Any], key: str, where: str, default: Any = None) -> str:
    if key not in mapping or mapping[key] is None:
        if default is None:
            raise ConfigError(f"configuration section [{where}] is missing required key {key!r}")
        return default
    return str(mapping[key])


def _bool(mapping: dict[str, Any], key: str, where: str, default: bool = False) -> bool:
    value = mapping.get(key, default)
    if isinstance(value, bool):
        return value
    raise ConfigError(f"[{where}].{key} must be a boolean, got {value!r}")


def _int(mapping: dict[str, Any], key: str, where: str, default: int | None = None) -> int | None:
    value = mapping.get(key, default)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"[{where}].{key} must be an integer, got {value!r}") from None


def _float(mapping: dict[str, Any], key: str, where: str, default: float) -> float:
    value = mapping.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ConfigError(f"[{where}].{key} must be a number, got {value!r}") from None


def _str_tuple(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if not isinstance(item, str):
                raise ConfigError(f"[{where}] must contain only strings, got {item!r}")
            out.append(item)
        return tuple(out)
    raise ConfigError(f"[{where}] must be a string or list of strings, got {value!r}")


def _expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path))).resolve()


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------


def _parse_agents(raw: dict[str, Any]) -> dict[str, AgentConfig]:
    agents: dict[str, AgentConfig] = {}
    for name, body in raw.items():
        where = f"agents.{name}"
        if not isinstance(body, dict):
            raise ConfigError(f"[{where}] must be a table")
        prompt_via = _str(body, "prompt_via", where)
        if prompt_via not in {"stdin", "arg", "file"}:
            raise ConfigError(
                f"[{where}].prompt_via must be one of stdin|arg|file, got {prompt_via!r}"
            )
        sandbox_by_mode: dict[str, str] = {}
        for mode, value in (body.get("sandbox_by_mode") or {}).items():
            sandbox_by_mode[str(mode)] = str(value)
        extra_by_mode: dict[str, tuple[str, ...]] = {}
        for mode, value in (body.get("extra_args_by_mode") or {}).items():
            extra_by_mode[str(mode)] = _str_tuple(value, f"{where}.extra_args_by_mode.{mode}")
        agents[name] = AgentConfig(
            name=name,
            command=_str(body, "command", where),
            args=_str_tuple(body.get("args"), f"{where}.args"),
            prompt_via=prompt_via,
            workdir=body.get("workdir"),
            sandbox_by_mode=sandbox_by_mode,
            extra_args_by_mode=extra_by_mode,
            timeout_seconds=_int(body, "timeout_seconds", where),
            message_file=bool(body.get("message_file", False)),
            env={str(k): str(v) for k, v in (body.get("env") or {}).items()},
            output_file=body.get("output_file"),
            require_nonempty_output=_bool(body, "require_nonempty_output", where, False),
            prompt_content=_str(body, "prompt_content", where, "full"),
        )
    return agents


def _parse_modes(raw: dict[str, Any]) -> dict[str, ModeConfig]:
    modes: dict[str, ModeConfig] = {}
    for name, body in raw.items():
        where = f"modes.{name}"
        if not isinstance(body, dict):
            raise ConfigError(f"[{where}] must be a table")
        modes[name] = ModeConfig(
            name=name,
            writes=_bool(body, "writes", where, False),
            allows_branch_creation=_bool(body, "allows_branch_creation", where, False),
            allows_main=_bool(body, "allows_main", where, False),
            requires_named_branch=_bool(body, "requires_named_branch", where, False),
        )
    return modes


def _parse_machines(raw: dict[str, Any]) -> dict[str, MachineConfig]:
    machines: dict[str, MachineConfig] = {}
    for name, body in raw.items():
        where = f"machines.{name}"
        if not isinstance(body, dict):
            raise ConfigError(f"[{where}] must be a table")
        agents = _str_tuple(body.get("agents"), f"{where}.agents")
        machines[name] = MachineConfig(
            name=name,
            enabled=_bool(body, "enabled", where, True),
            ssh=body.get("ssh"),
            ssh_user=body.get("ssh_user"),
            ssh_options=_str_tuple(body.get("ssh_options"), f"{where}.ssh_options"),
            repo=body.get("repo"),
            worktree_root=body.get("worktree_root"),
            create_worktree=_bool(body, "create_worktree", where, False),
            cleanup_worktree=_bool(body, "cleanup_worktree", where, False),
            agents=agents,
            gpt=_bool(body, "gpt", where, False),
            python=_str(body, "python", where, "python3"),
            remote_state_dir=_str(body, "remote_state_dir", where, "~/.local/share/tessallite-bot"),
            local=_bool(body, "local", where, False),
        )
    return machines


def _parse_worker(raw: dict[str, Any]) -> WorkerConfig:
    where = "worker"
    return WorkerConfig(
        governing_files=_str_tuple(raw.get("governing_files"), f"{where}.governing_files"),
        extra_instructions=str(raw.get("extra_instructions", "")),
        include_full_plan=_bool(raw, "include_full_plan", where, True),
        verify_remote_before_run=_bool(raw, "verify_remote_before_run", where, True),
        require_clean_worktree=_bool(raw, "require_clean_worktree", where, False),
        result_file=_str(raw, "result_file", where, "result.json"),
        lock_file=_str(raw, "lock_file", where, "machine.lock"),
        lock_wait_seconds=_float(raw, "lock_wait_seconds", where, 0.0),
        protected_branches=_str_tuple(raw.get("protected_branches", ["main"]), f"{where}.protected_branches"),
        detect_foreign_agents=_bool(raw, "detect_foreign_agents", where, True),
        block_on_foreign_agent=_bool(raw, "block_on_foreign_agent", where, False),
    )


def _parse_paths(raw: dict[str, Any]) -> PathsConfig:
    state_root = _expand(_str(raw, "state_root", "paths"))
    return PathsConfig(
        state_root=state_root,
        database=_expand(_str(raw, "database", "paths", str(state_root / "state.sqlite3"))),
        plans_dir=_expand(_str(raw, "plans_dir", "paths", str(state_root / "plans"))),
        local_work_dir=_expand(_str(raw, "local_work_dir", "paths", str(state_root / "work"))),
    )


def _default_config_path() -> Path:
    env = os.environ.get("TESSALLITE_BOT_CONFIG")
    if env:
        return _expand(env)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "tessallite-bot" / "config.toml"


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    """Load and validate the TOML configuration."""
    config_path = _expand(str(path)) if path else _default_config_path()
    if not config_path.is_file():
        raise ConfigError(
            f"configuration file not found: {config_path}\n"
            "Copy config.example.toml to that location and edit it; tessallite-bot has no "
            "built-in machine, repository or agent defaults."
        )
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_path} is not valid TOML: {exc}") from None

    git_raw = raw.get("git") or {}
    planner_raw = raw.get("planner") or {}
    gpt_raw = raw.get("gpt") or {}
    dispatch_raw = raw.get("dispatch") or {}
    validation_raw = raw.get("validation") or {}
    paths_raw = raw.get("paths") or {}

    git = GitConfig(
        repository=git_raw.get("repository"),
        remote_url=git_raw.get("remote_url"),
        allowed_remotes=_str_tuple(git_raw.get("allowed_remotes"), "git.allowed_remotes"),
        fetch_before_run=_bool(git_raw, "fetch_before_run", "git", False),
        allow_dirty_worktree=_bool(git_raw, "allow_dirty_worktree", "git", False),
    )

    planner = PlannerConfig(
        agent=_str(planner_raw, "agent", "planner"),
        system_prompt=_str(planner_raw, "system_prompt", "planner"),
        max_passes=_int(planner_raw, "max_passes", "planner", 1) or 1,
        timeout_seconds=_int(planner_raw, "timeout_seconds", "planner", 900) or 900,
        extra_instructions=str(planner_raw.get("extra_instructions", "")),
        follow_up_requires_dependency=_bool(
            planner_raw, "follow_up_requires_dependency", "planner", True
        ),
    )

    gpt = GptConfig(
        command=_str(gpt_raw, "command", "gpt"),
        args=_str_tuple(gpt_raw.get("args"), "gpt.args"),
        timeout_seconds=_int(gpt_raw, "timeout_seconds", "gpt", 3600) or 3600,
        prompt_via=_str(gpt_raw, "prompt_via", "gpt", "arg"),
    )

    dispatch = DispatchConfig(
        poll_interval_seconds=_float(dispatch_raw, "poll_interval_seconds", "dispatch", 5.0),
        max_jobs_per_machine=_int(dispatch_raw, "max_jobs_per_machine", "dispatch", 1) or 1,
        ssh_connect_timeout=_int(dispatch_raw, "ssh_connect_timeout", "dispatch", 15) or 15,
        remote_command_timeout=_int(dispatch_raw, "remote_command_timeout", "dispatch", 120) or 120,
        result_poll_seconds=_float(dispatch_raw, "result_poll_seconds", "dispatch", 5.0),
    )

    validation = ValidationConfig(
        allowed_modes=_str_tuple(validation_raw.get("allowed_modes"), "validation.allowed_modes"),
        require_branch_in_plan=_bool(validation_raw, "require_branch_in_plan", "validation", True),
        require_plan_mentions_machine=_bool(
            validation_raw, "require_plan_mentions_machine", "validation", True
        ),
        max_jobs_per_plan=_int(validation_raw, "max_jobs_per_plan", "validation", 32) or 32,
        plan_id_prefix=_str(validation_raw, "plan_id_prefix", "validation", "P"),
    )

    paths = _parse_paths(paths_raw)
    worker = _parse_worker(raw.get("worker") or {})
    agents = _parse_agents(raw.get("agents") or {})
    modes = _parse_modes(raw.get("modes") or {})
    machines = _parse_machines(raw.get("machines") or {})
    aliases = {str(k): str(v) for k, v in (raw.get("aliases") or {}).items()}
    web_raw = raw.get("web") or {}
    web = WebConfig(
        host=_str(web_raw, "host", "web", "127.0.0.1"),
        port=_int(web_raw, "port", "web", 8123) or 8123,
        token=str(web_raw["token"]) if "token" in web_raw and web_raw["token"] is not None else None,
        cors_origins=_str_tuple(web_raw.get("cors_origins", ["*"]), "web.cors_origins"),
        background_tick=_bool(web_raw, "background_tick", "web", True),
        background_tick_interval_seconds=_float(
            web_raw, "background_tick_interval_seconds", "web", 5.0
        ),
    )

    config = Config(
        source=config_path,
        git=git,
        planner=planner,
        gpt=gpt,
        dispatch=dispatch,
        validation=validation,
        paths=paths,
        worker=worker,
        agents=agents,
        modes=modes,
        machines=machines,
        aliases=aliases,
        web=web,
    )

    _cross_validate(config)
    return config


def _cross_validate(config: Config) -> None:
    """Reject configurations that cannot work, before anything is executed."""
    if not config.machines:
        raise ConfigError("no [machines.*] sections are configured")
    if not config.agents:
        raise ConfigError("no [agents.*] sections are configured")
    if not config.modes:
        raise ConfigError("no [modes.*] sections are configured")
    if config.planner.agent not in config.agents:
        raise ConfigError(
            f"[planner].agent = {config.planner.agent!r} is not a configured agent "
            f"({', '.join(sorted(config.agents))})"
        )
    if not config.validation.allowed_modes:
        raise ConfigError("[validation].allowed_modes must list at least one mode")
    unknown = [m for m in config.validation.allowed_modes if m not in config.modes]
    if unknown:
        raise ConfigError(
            f"[validation].allowed_modes references unconfigured modes: {', '.join(unknown)}"
        )
    for machine in config.machines.values():
        if not machine.enabled:
            continue
        if not machine.local and not machine.ssh:
            raise ConfigError(
                f"[machines.{machine.name}] is enabled but has no 'ssh' target and is not local"
            )
        for agent_name in machine.agents:
            if agent_name not in config.agents:
                raise ConfigError(
                    f"[machines.{machine.name}].agents references unconfigured agent "
                    f"{agent_name!r}"
                )
        if machine.gpt and not config.gpt.command:
            raise ConfigError(f"[machines.{machine.name}] declares gpt = true but [gpt] has no command")
    for alias, target in config.aliases.items():
        if target not in config.machines:
            raise ConfigError(f"[aliases].{alias} points at unconfigured machine {target!r}")
