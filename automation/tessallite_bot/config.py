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
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config_sections import (
    ChatConfig,
    NotificationConfig,
    OperatorConfig,
    RepositoryConfig,
    SavedPlanConfig,
    ScheduleConfig,
    is_ip_literal,
    parse_chat,
    parse_notifications,
    parse_operators,
    ChiefConfig,
    parse_chief,
    parse_watch,
    parse_repositories,
    parse_saved_plans,
    parse_schedules,
)
from .models import AgentConfig, ConfigError
from .roles import RoleConfig, check_steps, parse_roles
from .scenario_defs import ScenarioDefinition, parse_scenarios
from .tool_registry import ADAPTER_OUTCOMES, ToolDefinition, parse_tools

__all__ = [
    "ConfigError",
    "AgentConfig",
    "DispatchConfig",
    "GitConfig",
    "MachineConfig",
    "ModeConfig",
    "PathsConfig",
    "PlannerConfig",
    "ValidationConfig",
    "WorkerConfig",
    "WebConfig",
    "RepositoryConfig",
    "SavedPlanConfig",
    "ScheduleConfig",
    "NotificationConfig",
    "ChatConfig",
    "Config",
    "load_config",
    "load_env_file",
    "DEFAULT_REPOSITORY",
]

# The name given to the repository described by the legacy [git] section when
# the file declares no [repositories.*] tables.
DEFAULT_REPOSITORY = "default"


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
    python: str
    remote_state_dir: str
    local: bool
    capabilities: tuple[str, ...] = ()
    max_jobs: int | None = None
    checkouts: dict[str, str] = field(default_factory=dict)
    # how remote commands reach the host's shell: "posix" (sent as they are) or
    # "windows-wsl" (a Windows host whose SSH opens cmd.exe; commands run in WSL bash)
    remote_shell: str = "posix"
    # how a job's worker is started so it outlives the SSH session: "setsid" (nohup setsid), or
    # "systemd-user" (a transient systemd --user unit), needed where the session's end stops its
    # processes (WSL on Windows)
    worker_launch: str = "setsid"
    # folders put before PATH when a job's worker starts: an SSH command does not read the
    # login profile, so tools in folders it adds (~/.local/bin) are not found otherwise
    path_prepend: tuple[str, ...] = ()
    # hold an SSH session open while jobs run there (machine_awake): WSL stops a distro it
    # considers idle, services inside do not count.  Default: on for windows-wsl machines.
    keep_awake: bool = False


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
    # harnesses the Chief of Staff moves to when ``agent`` is refused for a provider reason
    fallback_agents: tuple[str, ...] = ()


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
    stop_job_processes: bool = True
    remove_job_containers: bool = True
    job_process_grace_seconds: float = 10.0
    wip_patch_max_bytes: int = 5_000_000
    # a container image (for example "alpine:3.20") that removes what is left of a job's worktree
    # when git has already dropped it but files written as root by a test container remain;
    # empty: such leftovers stay and are reported
    leftover_cleanup_image: str = ""
    # a job worktree kept for unsaved work (or left by a crash) is removed after this many hours
    kept_worktree_hours: float = 48.0
    # finished plans' folders on the controller, and job folders on every machine, are removed once
    # nothing in them changed for this many days, checked once a day (owner, 21 Dec 2026); 0 keeps them
    folder_retention_days: float = 7.0


@dataclass(frozen=True)
class DispatchConfig:
    poll_interval_seconds: float
    max_jobs_per_machine: int
    ssh_connect_timeout: int
    remote_command_timeout: int
    result_poll_seconds: float
    harness_defaults_refresh_seconds: float = 600.0
    # a Windows host's wsl.exe sometimes fails to reach WSL before running anything; the command
    # is then sent again, at most this many more times
    wsl_launch_retries: int = 2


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
    # a second folder (on the host, outside the container) that keeps every settings backup
    # and the settings in use (config_store.mirror); None: backups stay in the state folder
    config_backup_mirror: Path | None = None
    # where merges into the integration branch are worked; empty: <local_work_dir>/merges.  A
    # folder under the test queue's shared root lets a merge's tests run on the faster test
    # machine (22 Nov 2026: merges outside it ran their full gate on the Deploy fallback)
    merge_work_dir: Path | None = None

    @property
    def merges(self) -> Path:
        return self.merge_work_dir or self.local_work_dir / "merges"


@dataclass(frozen=True)
class WebConfig:
    host: str = "127.0.0.1"
    port: int = 8123
    token: str | None = None
    token_env: str | None = None
    cors_origins: tuple[str, ...] = ()
    background_tick: bool = True
    background_tick_interval_seconds: float = 5.0
    # cards a list shows before its "+N more" button (lanes at work or waiting always show); 0 shows all
    visible_cards: int = 5


# Every top-level section load_config reads.  Any other one stays in the file with no effect; it
# is listed (Config.ignored_sections) rather than refused, so an old file still starts.
KNOWN_SECTIONS = frozenset({
    "actions", "agents", "aliases", "chat", "chief", "dispatch", "git", "machines", "modes",
    "notifications", "operators", "paths", "planner", "plans", "repositories", "roles",
    "scenarios", "schedules", "tools", "validation", "watch", "web", "worker",
})


@dataclass(frozen=True)
class Config:
    source: Path
    git: GitConfig
    planner: PlannerConfig
    dispatch: DispatchConfig
    validation: ValidationConfig
    paths: PathsConfig
    worker: WorkerConfig
    agents: dict[str, AgentConfig]
    modes: dict[str, ModeConfig]
    machines: dict[str, MachineConfig]
    aliases: dict[str, str]
    web: WebConfig = field(default_factory=WebConfig)
    repositories: dict[str, RepositoryConfig] = field(default_factory=dict)
    saved_plans: dict[str, SavedPlanConfig] = field(default_factory=dict)
    schedules: dict[str, ScheduleConfig] = field(default_factory=dict)
    notifications: dict[str, NotificationConfig] = field(default_factory=dict)
    chat: ChatConfig = field(default_factory=ChatConfig)
    operators: dict[str, OperatorConfig] = field(default_factory=dict)
    chief: ChiefConfig = field(default_factory=ChiefConfig)
    scenarios: dict[str, ScenarioDefinition] = field(default_factory=dict)
    tools: dict[str, ToolDefinition] = field(default_factory=dict)
    # the action catalogue and the roles (data/roles.toml with the file's [actions] and [roles])
    actions: dict[str, str] = field(default_factory=lambda: parse_roles(None, None)[0])
    roles: dict[str, RoleConfig] = field(default_factory=lambda: parse_roles(None, None)[1])
    # the watch's limits set in the file; data/watch.toml holds the defaults (watch.settings)
    watch: dict[str, int] = field(default_factory=dict)
    # top-level sections in the file that the program does not read (shown on the Settings page)
    ignored_sections: tuple[str, ...] = ()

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

    def default_repository(self) -> RepositoryConfig | None:
        """The repository a job works on when it names none."""
        marked = [r for r in self.repositories.values() if r.default]
        if marked:
            return marked[0]
        if len(self.repositories) == 1:
            return next(iter(self.repositories.values()))
        return None

    def repository(self, name: str | None) -> RepositoryConfig:
        if not name:
            repo = self.default_repository()
            if repo is None:
                raise ConfigError(
                    "the job names no repository and the configuration has no default "
                    f"repository (configured: {', '.join(sorted(self.repositories)) or 'none'})"
                )
            return repo
        try:
            return self.repositories[name]
        except KeyError:
            raise ConfigError(
                f"repository {name!r} is not configured "
                f"(configured repositories: {', '.join(sorted(self.repositories)) or 'none'})"
            ) from None

    def checkout(self, machine: MachineConfig, repository: str | None) -> str | None:
        """The path of ``machine``'s own checkout of ``repository`` (None if it has none)."""
        repo = self.repository(repository)
        path = machine.checkouts.get(repo.name)
        if path:
            return path
        default = self.default_repository()
        if machine.repo and default is not None and default.name == repo.name:
            return machine.repo
        return None

    def operator_harnesses(self, operator: OperatorConfig) -> tuple[str, ...]:
        machine = self.machines.get(operator.machine)
        return operator.allowed_harnesses or (machine.agents if machine else ())

    def operator_harness(self, operator: OperatorConfig) -> str:
        """The harness a Bot works with: its preferred one, else its first allowed one."""
        harnesses = self.operator_harnesses(operator)
        return operator.preferred_harness or (harnesses[0] if harnesses else "")

    def model_for(self, operator: OperatorConfig, harness: str | None) -> tuple[str, str]:
        """The model and effort a Bot asks of this harness; ("", "") keeps the harness's defaults.

        The old single model and effort count only for the Bot's preferred harness, so a model
        is never handed to a harness it does not belong to.
        """
        chosen = operator.harness_models.get(harness or "")
        if chosen:
            return chosen.get("model", ""), chosen.get("effort", "")
        if harness and harness == self.operator_harness(operator):
            return operator.model, operator.effort
        return "", ""

    def chief_model(self, harness: str | None) -> tuple[str, str]:
        """The model and effort the Chief of Staff asks of this harness; ("", "") keeps its defaults."""
        chosen = self.chief.harness_models.get(harness or "", {})
        return chosen.get("model", ""), chosen.get("effort", "")

    def find_operator(self, name: str | None) -> OperatorConfig | None:
        """An operator by id, display name or an earlier name (case-insensitive)."""
        if not name:
            return None
        key = name.strip().lower()
        for operator in self.operators.values():
            if key in (n.lower() for n in operator.known_as()):
                return operator
        return None

    def machine_capacity(self, machine: MachineConfig) -> int:
        return machine.max_jobs or self.dispatch.max_jobs_per_machine


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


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


def _visible_cards(web_raw: dict[str, Any]) -> int:
    value = _int(web_raw, "visible_cards", "web", WebConfig.visible_cards)
    if value is None or value < 0:
        raise ConfigError(f"[web].visible_cards must be 0 (show every card) or more, got {value!r}")
    return value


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
            model_args=_str_tuple(body.get("model_args"), f"{where}.model_args"),
            effort_args=_str_tuple(body.get("effort_args"), f"{where}.effort_args"),
            model_position=_int(body, "model_position", where) or 0,
            defaults_file=_str(body, "defaults_file", where, ""),
            session_args=_str_tuple(body.get("session_args"), f"{where}.session_args"),
            resume_args=_str_tuple(body.get("resume_args"), f"{where}.resume_args"),
            session_store=_str(body, "session_store", where, ""),
            default_model_key=_str(body, "default_model_key", where, ""),
            default_effort_key=_str(body, "default_effort_key", where, ""),
        )
    return agents


SSH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:-]*$")


def _ssh_name(body: dict[str, Any], key: str, where: str) -> str | None:
    """A host or user name for SSH; a leading '-' would be read as an option."""
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not SSH_NAME.fullmatch(value):
        raise ConfigError(f"[{where}].{key} must be a plain host or user name, got {value!r}")
    return value


def _remote_shell(body: dict[str, Any], where: str) -> str:
    value = str(body.get("remote_shell") or "posix")
    if value not in {"posix", "windows-wsl"}:
        raise ConfigError(f"[{where}].remote_shell must be posix or windows-wsl, got {value!r}")
    return value


WORKER_LAUNCHES = ("setsid", "systemd-user")


def _worker_launch(body: dict[str, Any], where: str) -> str:
    value = str(body.get("worker_launch") or "setsid")
    if value not in WORKER_LAUNCHES:
        raise ConfigError(f"[{where}].worker_launch must be {' or '.join(WORKER_LAUNCHES)}, got {value!r}")
    return value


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
            ssh=_ssh_name(body, "ssh", where),
            ssh_user=_ssh_name(body, "ssh_user", where),
            ssh_options=_str_tuple(body.get("ssh_options"), f"{where}.ssh_options"),
            repo=body.get("repo"),
            worktree_root=body.get("worktree_root"),
            create_worktree=_bool(body, "create_worktree", where, False),
            cleanup_worktree=_bool(body, "cleanup_worktree", where, False),
            agents=agents,
            python=_str(body, "python", where, "python3"),
            remote_state_dir=_str(body, "remote_state_dir", where, "~/.local/share/tessallite-bot"),
            local=_bool(body, "local", where, False),
            capabilities=_str_tuple(body.get("capabilities"), f"{where}.capabilities"),
            max_jobs=_int(body, "max_jobs", where, None),
            checkouts={str(k): str(v) for k, v in (body.get("checkouts") or {}).items()},
            remote_shell=_remote_shell(body, where),
            worker_launch=_worker_launch(body, where),
            path_prepend=_str_tuple(body.get("path_prepend"), f"{where}.path_prepend"),
            keep_awake=_bool(body, "keep_awake", where, _remote_shell(body, where) == "windows-wsl"),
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
        stop_job_processes=_bool(raw, "stop_job_processes", where, True),
        remove_job_containers=_bool(raw, "remove_job_containers", where, True),
        job_process_grace_seconds=_float(raw, "job_process_grace_seconds", where, 10.0),
        wip_patch_max_bytes=_int(raw, "wip_patch_max_bytes", where, 5_000_000),
        leftover_cleanup_image=_str(raw, "leftover_cleanup_image", where, ""),
        kept_worktree_hours=_float(raw, "kept_worktree_hours", where, 48.0),
        folder_retention_days=_float(raw, "folder_retention_days", where, 7.0),
    )


def _parse_paths(raw: dict[str, Any]) -> PathsConfig:
    state_root = _expand(_str(raw, "state_root", "paths"))
    return PathsConfig(
        state_root=state_root,
        database=_expand(_str(raw, "database", "paths", str(state_root / "state.sqlite3"))),
        plans_dir=_expand(_str(raw, "plans_dir", "paths", str(state_root / "plans"))),
        local_work_dir=_expand(_str(raw, "local_work_dir", "paths", str(state_root / "work"))),
        config_backup_mirror=_expand(mirror) if (mirror := _str(raw, "config_backup_mirror", "paths", "")) else None,
        merge_work_dir=_expand(merges) if (merges := _str(raw, "merge_work_dir", "paths", "")) else None,
    )


def _default_config_path() -> Path:
    env = os.environ.get("TESSALLITE_BOT_CONFIG")
    if env:
        return _expand(env)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "tessallite-bot" / "config.toml"


def _default_env_path() -> Path:
    env = os.environ.get("TESSALLITE_BOT_ENV_FILE")
    if env:
        return _expand(env)
    return _default_config_path().parent / ".env"


def load_env_file(path: str | os.PathLike[str] | None = None) -> list[str]:
    """Load ``KEY=VALUE`` lines into the environment without overriding it.

    The file holds secrets (the web token, webhook URLs).  It lives outside every
    repository; its values are never printed.  Returns the names that were set.
    """
    env_path = _expand(str(path)) if path else _default_env_path()
    if not env_path.is_file():
        return []
    loaded: list[str] = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def _web_token(web_raw: dict[str, Any]) -> tuple[str | None, str | None]:
    """The web token: inline, or read from the environment variable named by token_env."""
    token_env = web_raw.get("token_env")
    if token_env:
        token_env = str(token_env)
        value = os.environ.get(token_env)
        if not value:
            raise ConfigError(
                f"[web].token_env names {token_env!r} but that environment variable is not "
                "set; refusing to start the web server without its token"
            )
        return value, token_env
    if "token" in web_raw and web_raw["token"] is not None:
        return str(web_raw["token"]), None
    return None, None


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
        fallback_agents=_str_tuple(planner_raw.get("fallback_agents"), "planner.fallback_agents"),
    )

    dispatch = DispatchConfig(
        poll_interval_seconds=_float(dispatch_raw, "poll_interval_seconds", "dispatch", 5.0),
        max_jobs_per_machine=_int(dispatch_raw, "max_jobs_per_machine", "dispatch", 1) or 1,
        ssh_connect_timeout=_int(dispatch_raw, "ssh_connect_timeout", "dispatch", 15) or 15,
        remote_command_timeout=_int(dispatch_raw, "remote_command_timeout", "dispatch", 120) or 120,
        wsl_launch_retries=_int(dispatch_raw, "wsl_launch_retries", "dispatch", 2),
        result_poll_seconds=_float(dispatch_raw, "result_poll_seconds", "dispatch", 5.0),
        harness_defaults_refresh_seconds=_float(dispatch_raw, "harness_defaults_refresh_seconds", "dispatch", 600.0),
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
    token, token_env = _web_token(web_raw)
    web = WebConfig(
        host=_str(web_raw, "host", "web", "127.0.0.1"),
        port=_int(web_raw, "port", "web", 8123) or 8123,
        token=token,
        token_env=token_env,
        cors_origins=_str_tuple(web_raw.get("cors_origins", []), "web.cors_origins"),
        background_tick=_bool(web_raw, "background_tick", "web", True),
        background_tick_interval_seconds=_float(
            web_raw, "background_tick_interval_seconds", "web", 5.0
        ),
        visible_cards=_visible_cards(web_raw),
    )

    actions, role_table = parse_roles(raw.get("actions"), raw.get("roles"))
    config = Config(
        source=config_path,
        git=git,
        planner=planner,
        dispatch=dispatch,
        validation=validation,
        paths=paths,
        worker=worker,
        agents=agents,
        modes=modes,
        machines=machines,
        aliases=aliases,
        web=web,
        repositories=_repositories(raw, git, worker),
        saved_plans=parse_saved_plans(raw.get("plans") or {}),
        schedules=parse_schedules(raw.get("schedules") or {}),
        notifications=parse_notifications(raw.get("notifications") or {}),
        chat=parse_chat(raw.get("chat") or {}),
        operators=parse_operators(raw.get("operators") or {}),
        chief=parse_chief(raw.get("chief") or {}),
        watch=parse_watch(raw.get("watch") or {}),
        scenarios=parse_scenarios(raw.get("scenarios") or {}),
        tools=parse_tools(raw.get("tools") or {}),
        actions=actions,
        roles=role_table,
        ignored_sections=tuple(sorted(set(raw) - KNOWN_SECTIONS)),
    )

    _cross_validate(config)
    return config


def _repositories(raw: dict[str, Any], git: GitConfig, worker: WorkerConfig) -> dict[str, RepositoryConfig]:
    """The configured repositories, or one built from the legacy [git] section."""
    declared = parse_repositories(raw.get("repositories") or {})
    if declared:
        return declared
    return {
        DEFAULT_REPOSITORY: RepositoryConfig(
            name=DEFAULT_REPOSITORY,
            description=git.repository or "",
            remote_url=git.remote_url,
            allowed_remotes=git.allowed_remotes,
            protected_branches=worker.protected_branches,
            allow_protected_writes=(),
            branch_pattern=None,
            base_branch=None,
            default=True,
            fetch_before_run=git.fetch_before_run,
        )
    }


def _check_harness_models(config: Config, where: str, chosen_models: dict[str, dict[str, str]],
                          harnesses: tuple[str, ...]) -> None:
    """A Bot's or the Chief of Staff's model and effort per harness: only its own harnesses, and
    only harnesses that can take a model or an effort."""
    for name, chosen in chosen_models.items():
        if name not in harnesses:
            raise ConfigError(f"{where}.harness_models.{name}: not one of its harnesses ({', '.join(harnesses)})")
        agent = config.agents.get(name)
        if chosen.get("model") and agent is not None and not agent.model_args:
            raise ConfigError(f"{where}.harness_models.{name}: harness {name!r} has no model_args, "
                              "so it cannot be given a model")
        if chosen.get("effort") and agent is not None and not agent.effort_args:
            raise ConfigError(f"{where}.harness_models.{name}: harness {name!r} has no effort_args")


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
    stray = [a for a in config.planner.fallback_agents if a not in config.agents]
    if stray:
        raise ConfigError(
            f"[planner].fallback_agents names unconfigured agents: {', '.join(stray)}"
        )
    # any configured harness: a model kept for a harness the Chief no longer uses must not block
    # changing its harness; the pages offer only its own harnesses
    _check_harness_models(config, "[chief]", config.chief.harness_models, tuple(config.agents))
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
    for alias, target in config.aliases.items():
        if target not in config.machines:
            raise ConfigError(f"[aliases].{alias} points at unconfigured machine {target!r}")
    _cross_validate_fleet(config)
    for tool in config.tools.values():
        for project in tool.projects:
            if project not in config.repositories:
                raise ConfigError(f"[tools.{tool.name}] references missing project {project!r}")
    for scenario in config.scenarios.values():
        for project in scenario.projects:
            if project not in config.repositories:
                raise ConfigError(f"[scenarios.{scenario.name}] names unconfigured project {project!r}")
        # Legacy scenario steps without a registered tool remain readable.
        # Newly registered capabilities are validated when the runner claims them.
        for step in scenario.steps.values():
            tool = config.tools.get(step.tool)
            words = ADAPTER_OUTCOMES.get(tool.adapter) if tool else None
            missing = [w for w in (words or ()) if w not in step.outcomes]
            if scenario.enabled and missing:
                raise ConfigError(
                    f"[scenarios.{scenario.name}.steps.{step.event}] uses tool {tool.name!r}, which "
                    f"reports {' and '.join(words)}; declare outcome(s): {', '.join(missing)}"
                )
            if tool and tool.projects and any(p not in tool.projects for p in scenario.projects):
                raise ConfigError(f"[scenarios.{scenario.name}] tool {tool.name!r} excludes a selected project")
    check_steps(config)


def _cross_validate_fleet(config: Config) -> None:
    """Repositories, machine fleet fields, schedules and notification references."""
    defaults = [r.name for r in config.repositories.values() if r.default]
    if len(defaults) > 1:
        raise ConfigError(
            f"more than one repository is marked default: {', '.join(sorted(defaults))}"
        )
    for machine in config.machines.values():
        if machine.ssh and is_ip_literal(machine.ssh):
            raise ConfigError(
                f"[machines.{machine.name}].ssh is an IP address ({machine.ssh}); "
                "name the machine by its host name"
            )
        if machine.max_jobs is not None and machine.max_jobs < 1:
            raise ConfigError(f"[machines.{machine.name}].max_jobs must be at least 1")
        for repo_name in machine.checkouts:
            if repo_name not in config.repositories:
                raise ConfigError(
                    f"[machines.{machine.name}].checkouts names unconfigured repository "
                    f"{repo_name!r}"
                )
    for tool in config.tools.values():
        if tool.agent and tool.agent not in config.agents:
            raise ConfigError(f"[tools.{tool.name}].agent names unconfigured harness {tool.agent!r}")
    for operator in config.operators.values():
        where = f"[operators.{operator.name}]"
        machine = config.machines.get(operator.machine)
        if machine is None:
            raise ConfigError(f"{where}.machine names unconfigured machine {operator.machine!r}")
        harnesses = operator.allowed_harnesses or machine.agents
        missing = [h for h in harnesses if h not in machine.agents]
        if missing:
            raise ConfigError(
                f"{where}.allowed_harnesses lists {', '.join(missing)}, which machine "
                f"{machine.name!r} does not have (it has: {', '.join(machine.agents) or 'none'})"
            )
        _check_harness_models(config, where, operator.harness_models, harnesses)
        harness = config.agents.get(config.operator_harness(operator))
        if operator.model and harness is not None and not harness.model_args:
            raise ConfigError(f"{where}.model: harness {harness.name!r} has no model_args, "
                              "so it cannot be given a model")
        if operator.effort and harness is not None and not harness.effort_args:
            raise ConfigError(f"{where}.effort: harness {harness.name!r} has no effort_args")
        if operator.preferred_harness and operator.preferred_harness not in harnesses:
            raise ConfigError(
                f"{where}.preferred_harness {operator.preferred_harness!r} is not one of its harnesses"
            )
        for role_name in operator.roles:
            role = config.roles.get(role_name)
            if role is None:
                raise ConfigError(f"{where}.roles names {role_name!r}, which is not a role "
                                  f"(roles: {', '.join(sorted(r for r in config.roles if not config.roles[r].pinned))})")
            if role.pinned:
                raise ConfigError(f"{where}.roles: {role.label} belongs to the Chief of Staff only")
            missing_modes = [m for m in role.modes if m not in config.modes]
            if missing_modes:
                raise ConfigError(f"{where}.roles: {role.label} needs task mode(s) {', '.join(missing_modes)}, "
                                  "which [modes] does not define")
        if operator.name in config.machines and operator.machine != operator.name:
            raise ConfigError(f"{where} has the name of another machine; choose a distinct name")
    for schedule in config.schedules.values():
        if schedule.plan not in config.saved_plans:
            raise ConfigError(
                f"[schedules.{schedule.name}].plan names unconfigured saved plan "
                f"{schedule.plan!r}"
            )
