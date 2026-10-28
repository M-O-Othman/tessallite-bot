"""Shared data types.

Kept separate from :mod:`tessallite_bot.config` so that the worker runner and the
agent adapters can be copied to a worker host on their own, without dragging
the whole configuration loader along.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["ConfigError", "AgentConfig", "AgentContext", "valid_plan_id"]


class ConfigError(Exception):
    """Raised when the configuration is missing, malformed or incomplete."""


def valid_plan_id(value: str) -> bool:
    """A safe legacy plan path component, including dotted custom prefixes."""
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value) is not None


@dataclass(frozen=True)
class AgentConfig:
    """How to invoke one coding-agent CLI.

    ``args`` is a template list.  Placeholders are substituted from the
    execution context; unknown placeholders are an error, never silently
    emptied.
    """

    name: str
    command: str
    args: tuple[str, ...]
    prompt_via: str  # "stdin" | "arg" | "file"
    workdir: str | None
    sandbox_by_mode: dict[str, str]
    extra_args_by_mode: dict[str, tuple[str, ...]]
    timeout_seconds: int | None
    message_file: bool  # True when args write the final message to {message_file}
    env: dict[str, str] = field(default_factory=dict)
    output_file: str | None = None
    require_nonempty_output: bool = False
    prompt_content: str = "full"  # "full" (plan + excerpt) | "task" (excerpt only)
    # how a Bot's own model and effort reach this harness: templates with {model} / {effort},
    # inserted after ``model_position`` entries of ``args``; empty means it cannot take one
    model_args: tuple[str, ...] = ()
    effort_args: tuple[str, ...] = ()
    model_position: int = 0
    # where the harness keeps its own default model and effort on each machine (a TOML file),
    # so a Bot without its own model shows what it really runs; empty keys = not readable
    defaults_file: str = ""
    default_model_key: str = ""
    default_effort_key: str = ""

    def args_for_mode(self, mode: str) -> tuple[str, ...]:
        return tuple(self.args) + tuple(self.extra_args_by_mode.get(mode, ()))


@dataclass
class AgentContext:
    """Everything a configured template may refer to."""

    repo: str
    mode: str
    plan_id: str
    job_id: str
    prompt_file: str
    message_file: str
    log_file: str
    plan_file: str
    sandbox: str = ""

    def as_mapping(self) -> dict[str, str]:
        return {
            "repo": self.repo,
            "mode": self.mode,
            "sandbox": self.sandbox,
            "prompt_file": self.prompt_file,
            "message_file": self.message_file,
            "log_file": self.log_file,
            "plan_id": self.plan_id,
            "job_id": self.job_id,
            "plan_file": self.plan_file,
        }
