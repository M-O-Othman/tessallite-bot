"""Configuration sections added for repositories, saved plans, schedules,
notifications and the chat page.

Kept apart from :mod:`tessallite_bot.config` so that the loader stays readable.
Like the rest of the configuration, nothing here carries a site fact: every
repository, plan, schedule and channel is a table in the TOML file.

Saved plans are parsed leniently on purpose.  A plan the owner is still writing
must not stop the coordinator from starting; whether a plan is complete enough
to save or to run is decided by :mod:`tessallite_bot.saved_plans`.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .content import load_toml
from .models import ConfigError
from .roles import DEFAULT_BOT_ROLES

# A model or effort name goes into a harness's argument list: a plain name, never a flag
# (a leading "-") or a {placeholder}.
MODEL_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,80}$")


def model_value(value: Any, where: str, key: str) -> str:
    text = str(value or "").strip()
    if text and not MODEL_VALUE.fullmatch(text):
        raise ConfigError(f"[{where}].{key} must be a plain name (letters, digits and . _ : / @ -), got {text!r}")
    return text

__all__ = [
    "parse_watch",
    "WATCH_DEFAULTS_FILE",
    "RepositoryConfig",
    "SavedPlanConfig",
    "ScheduleConfig",
    "NotificationConfig",
    "ChatConfig",
    "OperatorConfig",
    "ChiefConfig",
    "CHIEF_ID",
    "parse_chief",
    "model_value",
    "AVATARS",
    "JOB_PURPOSES",
    "parse_operators",
    "BRANCH_RULES",
    "NOTIFICATION_KINDS",
    "NOTIFICATION_EVENTS",
    "parse_repositories",
    "parse_saved_plans",
    "parse_schedules",
    "parse_notifications",
    "parse_chat",
    "is_ip_literal",
]

BRANCH_RULES = ("fixed", "dynamic", "none")
NOTIFICATION_KINDS = ("file", "command", "webhook")
# Abstract glyphs the pages can draw for an Operator (no uploads, no faces).
# The avatar id of the Chief of Staff; no Bot may use it.
CHIEF_ID = "chief"
AVATARS = ("compass", "prism", "orbit", "spark", "wave", "grid", "keystone", "delta")

# What a job is for, as the planner labels it; separate from its permission mode.
# A label, not proof of an outcome.
JOB_PURPOSES = ("inspect", "implement", "fix", "test", "review", "deploy", "merge", "other")

NOTIFICATION_EVENTS = ("started", "finished", "failed", "blocked", "stopped", "approval", "converged")


@dataclass(frozen=True)
class OperatorConfig:
    """Persistent Bot identity and execution profile (legacy config name).

    A Bot owns a name, avatar, machine, allowed coding harnesses and working
    guidance. Workers use its stable id to namespace dedicated job worktrees.
    The existing machine/agent runner remains the trusted execution engine.
    """

    name: str
    display_name: str
    avatar: str
    machine: str
    allowed_harnesses: tuple[str, ...]
    preferred_harness: str | None
    description: str
    instructions: str = ""
    personality: str = ""
    # the model and effort it asks of each harness ({harness: {"model", "effort"}}): a model belongs
    # to its harness (a GPT model cannot run on Claude Code); empty: the harness's own default
    harness_models: dict[str, dict[str, str]] = field(default_factory=dict)
    # earlier single model and effort, for its preferred harness only (kept for old files)
    model: str = ""
    effort: str = ""
    # names the Bot had before a rename: saved plans and schedules that use them still find it
    previous_names: tuple[str, ...] = ()
    # the kinds of work it takes on (data/roles.toml); several at once
    roles: tuple[str, ...] = DEFAULT_BOT_ROLES

    def known_as(self) -> tuple[str, ...]:
        """Its id, its name and its earlier names: every word a plan may use for it."""
        return (self.name, self.display_name, *self.previous_names)


@dataclass(frozen=True)
class ChiefConfig:
    """The Chief of Staff's identity: how it is shown and how it speaks.

    The Chief of Staff is software-controlled planning and coordination, not a
    coding Bot; this profile only shapes its name, picture and voice.
    """

    display_name: str = "Chief of Staff"
    # fixed: the one Chief of Staff always holds this role; [chief].role is refused
    role: str = "Chief of Staff"
    avatar: str = "keystone"
    personality: str = ""
    instructions: str = ""
    # the hourly watch over running work (watch.py); 0 turns it off
    watch_interval_minutes: int = 60
    # the model and effort it asks of each of its harnesses, as a Bot's ({harness: {model, effort}})
    harness_models: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class RepositoryConfig:
    """One repository the fleet may work on (a Project in the pages)."""

    name: str
    description: str
    remote_url: str | None
    allowed_remotes: tuple[str, ...]
    protected_branches: tuple[str, ...]
    allow_protected_writes: tuple[str, ...]
    branch_pattern: str | None
    base_branch: str | None
    default: bool
    fetch_before_run: bool
    display_name: str = ""
    # the project's own local deployment and CI commands, for plans to refer to
    ci_command: str = ""
    deploy_command: str = ""
    # the hosted copy a reviewer reads ("owner/name" on GitHub) when the remote itself is
    # not reachable by the reviewer; empty = derived from remote_url
    review_repository: str = ""
    # how this project's reviews reach the code: "repository" (the reviewer opens the hosted
    # repository) or "diff" (the change is put in the prompt); empty = review_by in
    # data/loop_prompts.toml
    review_by: str = ""
    # rules every fixer on this project receives (tests to run, where to push, scratch space)
    instructions: str = ""
    # the project's issue tracker: every loop review finding is registered there as soon as
    # the review is read (issue_hub.py); empty project = no registration
    issue_hub_project: str = ""
    issue_hub_repository: str = ""
    issue_hub_command: tuple[str, ...] = ("issue",)
    # path patterns (fnmatch; "*" also matches "/") of the owner's documents: a branch that
    # changes one does not merge until the owner allows it (merge_owner.ask_owner_documents)
    owner_documents: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return self.display_name or self.name


@dataclass(frozen=True)
class SavedPlanConfig:
    """A workflow the owner wrote in their own words and saved."""

    name: str
    description: str
    text: str
    repository: str | None
    branch_rule: str | None
    branch: str | None
    branch_pattern: str | None
    machines: tuple[str, ...]
    max_runs: int | None
    until: str | None
    stop_on: tuple[str, ...]
    stop_when_output_contains: str | None
    notify: tuple[str, ...]
    approve_before: tuple[str, ...]
    template: str | None


@dataclass(frozen=True)
class ScheduleConfig:
    name: str
    plan: str
    every: str | None
    daily_at: str | None
    enabled: bool
    skip_if_running: bool


@dataclass(frozen=True)
class NotificationConfig:
    name: str
    kind: str
    path: str | None
    command: tuple[str, ...]
    url_env: str | None
    events: tuple[str, ...]
    enabled: bool


@dataclass(frozen=True)
class ChatConfig:
    confirm_before_dispatch: bool = True
    recent_plans: int = 10


# --------------------------------------------------------------------------
# small typed readers (the loader's own helpers live in config.py; these are
# local so that this module does not import the loader)
# --------------------------------------------------------------------------


def _table(body: Any, where: str) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ConfigError(f"[{where}] must be a table")
    return body


def _opt_str(body: dict[str, Any], key: str, where: str) -> str | None:
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigError(f"[{where}].{key} must be a string, got {value!r}")
    return value


def _strs(body: dict[str, Any], key: str, where: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    value = body.get(key)
    if value is None:
        return default
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    raise ConfigError(f"[{where}].{key} must be a list of strings, got {value!r}")


def _flag(body: dict[str, Any], key: str, where: str, default: bool) -> bool:
    value = body.get(key, default)
    if isinstance(value, bool):
        return value
    raise ConfigError(f"[{where}].{key} must be true or false, got {value!r}")


def _opt_int(body: dict[str, Any], key: str, where: str) -> int | None:
    value = body.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"[{where}].{key} must be a whole number, got {value!r}")
    return value


def is_ip_literal(host: str) -> bool:
    """True when ``host`` is an IP address rather than a machine name."""
    candidate = host.strip().strip("[]")
    if "@" in candidate:
        candidate = candidate.split("@", 1)[1]
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------
# parsers
# --------------------------------------------------------------------------


def parse_repositories(raw: dict[str, Any]) -> dict[str, RepositoryConfig]:
    repositories: dict[str, RepositoryConfig] = {}
    for name, body in raw.items():
        where = f"repositories.{name}"
        body = _table(body, where)
        repositories[name] = RepositoryConfig(
            name=name,
            description=str(body.get("description", "")),
            remote_url=_opt_str(body, "remote_url", where),
            allowed_remotes=_strs(body, "allowed_remotes", where),
            protected_branches=_strs(body, "protected_branches", where, ("main",)),
            allow_protected_writes=_strs(body, "allow_protected_writes", where),
            branch_pattern=_opt_str(body, "branch_pattern", where),
            base_branch=_opt_str(body, "base_branch", where),
            default=_flag(body, "default", where, False),
            fetch_before_run=_flag(body, "fetch_before_run", where, False),
            display_name=str(body.get("display_name", "")),
            ci_command=str(body.get("ci_command", "")),
            deploy_command=str(body.get("deploy_command", "")),
            review_repository=str(body.get("review_repository", "")).strip(),
            review_by=_review_by(body, where),
            instructions=str(body.get("instructions", "")),
            issue_hub_project=str(body.get("issue_hub_project", "")).strip(),
            issue_hub_repository=str(body.get("issue_hub_repository", "")).strip(),
            issue_hub_command=_command(body, "issue_hub_command", where, ("issue",)),
            owner_documents=_strs(body, "owner_documents", where),
        )
    return repositories


def _command(body: dict[str, Any], key: str, where: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """A command as a list of words, or one line split on spaces."""
    value = body.get(key)
    if value in (None, "", []):
        return default
    words = value.split() if isinstance(value, str) else value
    if not isinstance(words, list) or not all(isinstance(w, str) and w for w in words):
        raise ConfigError(f"[{where}].{key} must be a command (a list of words)")
    return tuple(words)


REVIEW_BY = ("repository", "diff")


def _review_by(body: dict[str, Any], where: str) -> str:
    value = str(body.get("review_by", "")).strip()
    if value and value not in REVIEW_BY:
        raise ConfigError(f"[{where}].review_by must be one of {', '.join(REVIEW_BY)}, got {value!r}")
    return value


def _harness_models(body: dict[str, Any], where: str) -> dict[str, dict[str, str]]:
    raw = body.get("harness_models") or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"[{where}].harness_models must be a table of harnesses")
    out: dict[str, dict[str, str]] = {}
    for harness, choice in raw.items():
        if not isinstance(choice, dict):
            raise ConfigError(f"[{where}.harness_models.{harness}] must be a table with model and effort")
        unknown = set(choice) - {"model", "effort"}
        if unknown:
            raise ConfigError(f"[{where}.harness_models.{harness}] has unknown key(s): {', '.join(sorted(unknown))}")
        picked = {k: model_value(choice.get(k), f"{where}.harness_models.{harness}", k) for k in ("model", "effort")}
        if any(picked.values()):
            out[str(harness)] = picked
    return out


def parse_operators(raw: dict[str, Any]) -> dict[str, OperatorConfig]:
    operators: dict[str, OperatorConfig] = {}
    for name, body in raw.items():
        where = f"operators.{name}"
        if name == CHIEF_ID:
            raise ConfigError(f"[{where}]: {CHIEF_ID!r} is reserved for the Chief of Staff")
        body = _table(body, where)
        avatar = _opt_str(body, "avatar", where) or AVATARS[len(operators) % len(AVATARS)]
        if avatar not in AVATARS:
            raise ConfigError(f"[{where}].avatar must be one of {', '.join(AVATARS)}, got {avatar!r}")
        machine = _opt_str(body, "machine", where)
        if not machine:
            raise ConfigError(f"[{where}] must name the machine it works on")
        operators[name] = OperatorConfig(
            name=name,
            display_name=str(body.get("display_name") or name),
            avatar=avatar,
            machine=machine,
            allowed_harnesses=_strs(body, "allowed_harnesses", where),
            preferred_harness=_opt_str(body, "preferred_harness", where),
            description=str(body.get("description", "")),
            instructions=str(body.get("instructions", "")),
            personality=str(body.get("personality", "")),
            model=model_value(body.get("model"), where, "model"),
            effort=model_value(body.get("effort"), where, "effort"),
            previous_names=_strs(body, "previous_names", where),
            roles=_strs(body, "roles", where) or DEFAULT_BOT_ROLES,
            harness_models=_harness_models(body, where),
        )
    # every word a plan may use for a Bot must point at one Bot only
    seen: dict[str, str] = {}
    for bot in operators.values():
        for word in {n.lower() for n in bot.known_as()}:
            if word in seen and seen[word] != bot.name:
                raise ConfigError(f"[operators.{bot.name}]: the name {word!r} is also used by Bot {seen[word]!r}; "
                                  "a plan could not tell them apart")
            seen[word] = bot.name
    return operators


def parse_chief(raw: dict[str, Any]) -> ChiefConfig:
    body = _table(raw, "chief")
    default = ChiefConfig()
    if "role" in body:
        raise ConfigError("[chief].role: the Chief of Staff's role is fixed; remove this key")
    avatar = _opt_str(body, "avatar", "chief") or default.avatar
    if avatar not in AVATARS:
        raise ConfigError(f"[chief].avatar must be one of {', '.join(AVATARS)}, got {avatar!r}")
    interval = body.get("watch_interval_minutes", default.watch_interval_minutes)
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 0:
        raise ConfigError("[chief].watch_interval_minutes must be a whole number of minutes, 0 or more")
    return ChiefConfig(
        display_name=str(body.get("display_name") or default.display_name),
        avatar=avatar,
        personality=str(body.get("personality", "")),
        instructions=str(body.get("instructions", "")),
        watch_interval_minutes=interval,
        harness_models=_harness_models(body, "chief"),
    )


def parse_saved_plans(raw: dict[str, Any]) -> dict[str, SavedPlanConfig]:
    plans: dict[str, SavedPlanConfig] = {}
    for name, body in raw.items():
        where = f"plans.{name}"
        body = _table(body, where)
        plans[name] = SavedPlanConfig(
            name=name,
            description=str(body.get("description", "")),
            text=str(body.get("text", "")),
            repository=_opt_str(body, "repository", where),
            branch_rule=_opt_str(body, "branch_rule", where),
            branch=_opt_str(body, "branch", where),
            branch_pattern=_opt_str(body, "branch_pattern", where),
            machines=_strs(body, "machines", where),
            max_runs=_opt_int(body, "max_runs", where),
            until=_opt_str(body, "until", where),
            stop_on=_strs(body, "stop_on", where),
            stop_when_output_contains=_opt_str(body, "stop_when_output_contains", where),
            notify=_strs(body, "notify", where),
            approve_before=_strs(body, "approve_before", where),
            template=_opt_str(body, "template", where),
        )
    return plans


def parse_schedules(raw: dict[str, Any]) -> dict[str, ScheduleConfig]:
    schedules: dict[str, ScheduleConfig] = {}
    for name, body in raw.items():
        where = f"schedules.{name}"
        body = _table(body, where)
        plan = _opt_str(body, "plan", where)
        if plan is None:
            raise ConfigError(f"[{where}] must name the saved plan it runs (plan = \"...\")")
        every = _opt_str(body, "every", where)
        daily_at = _opt_str(body, "daily_at", where)
        if bool(every) == bool(daily_at):
            raise ConfigError(f"[{where}] needs exactly one of 'every' or 'daily_at'")
        schedules[name] = ScheduleConfig(
            name=name,
            plan=plan,
            every=every,
            daily_at=daily_at,
            enabled=_flag(body, "enabled", where, True),
            skip_if_running=_flag(body, "skip_if_running", where, True),
        )
    return schedules


def parse_notifications(raw: dict[str, Any]) -> dict[str, NotificationConfig]:
    channels: dict[str, NotificationConfig] = {}
    for name, body in raw.items():
        where = f"notifications.{name}"
        body = _table(body, where)
        kind = _opt_str(body, "kind", where) or ""
        if kind not in NOTIFICATION_KINDS:
            raise ConfigError(
                f"[{where}].kind must be one of {', '.join(NOTIFICATION_KINDS)}, got {kind!r}"
            )
        events = _strs(body, "events", where, NOTIFICATION_EVENTS)
        unknown = [e for e in events if e not in NOTIFICATION_EVENTS]
        if unknown:
            raise ConfigError(f"[{where}].events has unknown events: {', '.join(unknown)}")
        channel = NotificationConfig(
            name=name,
            kind=kind,
            path=_opt_str(body, "path", where),
            command=_strs(body, "command", where),
            url_env=_opt_str(body, "url_env", where),
            events=events,
            enabled=_flag(body, "enabled", where, True),
        )
        if kind == "file" and not channel.path:
            raise ConfigError(f"[{where}] is a file channel but has no 'path'")
        if kind == "command" and not channel.command:
            raise ConfigError(f"[{where}] is a command channel but has no 'command'")
        if kind == "webhook" and not channel.url_env:
            raise ConfigError(
                f"[{where}] is a webhook channel but has no 'url_env' (the URL is a secret "
                "and is read from that environment variable)"
            )
        channels[name] = channel
    return channels


def parse_chat(raw: dict[str, Any]) -> ChatConfig:
    where = "chat"
    raw = _table(raw, where)
    recent = _opt_int(raw, "recent_plans", where)
    return ChatConfig(
        confirm_before_dispatch=_flag(raw, "confirm_before_dispatch", where, True),
        recent_plans=recent if recent and recent > 0 else 10,
    )


WATCH_DEFAULTS_FILE = Path(__file__).resolve().parent / "data" / "watch.toml"


def parse_watch(raw: dict[str, Any]) -> dict[str, int]:
    """``[watch]``: the watch's limits set in the file (Setup, Loop, Limits and pacing).  Only the
    limits ``data/watch.toml`` defines may be set; a missing one keeps that file's default."""
    body = _table(raw, "watch")
    defaults = load_toml(WATCH_DEFAULTS_FILE)["limits"]
    unknown = sorted(set(body) - set(defaults))
    if unknown:
        raise ConfigError(f"[watch] does not set {', '.join(unknown)}; it sets {', '.join(sorted(defaults))}")
    out = {}
    for key, value in body.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < (1 if key == "failures_to_report" else 0):
            raise ConfigError(f"[watch].{key} must be a whole number of at least "
                              f"{1 if key == 'failures_to_report' else 0}")
        out[key] = value
    return out
