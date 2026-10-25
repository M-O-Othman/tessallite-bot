"""Coding-agent adapters.

The invocation of every agent CLI is described by the configuration file: the
binary, the argument template, how the prompt is delivered and which extra
arguments apply to a task mode.  This module contains no agent-specific
knowledge — it only renders the configured templates and runs them.

Template placeholders available in ``[agents.*] args`` / ``workdir``:

``{repo}``            checkout or worktree the agent works in
``{mode}``            task mode of the job
``{sandbox}``         sandbox value configured for that mode (may be empty)
``{prompt_file}``     file holding the prompt text
``{message_file}``    file the agent may write its final message to
``{log_file}``        file the agent's stdout/stderr is captured into
``{plan_id}`` / ``{job_id}``  identifiers of the running job
``{plan_file}``       the original workplan file
"""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from typing import Mapping

try:  # package import
    from .models import AgentConfig, AgentContext, ConfigError
except ImportError:  # standalone copy on a worker host
    from models import AgentConfig, AgentContext, ConfigError  # type: ignore

__all__ = ["render", "build_argv", "run_agent", "AgentRun"]


def render(template: str, context: Mapping[str, str]) -> str:
    """Substitute ``{placeholders}`` in a configured template."""
    values = dict(context)
    try:
        rendered = template.format_map(_StrictMapping(values))
    except KeyError as exc:
        raise ConfigError(
            f"template {template!r} refers to unknown placeholder {exc.args[0]!r}; "
            f"available placeholders: {', '.join(sorted(values))}"
        ) from None
    return rendered


class _StrictMapping(dict):
    def __missing__(self, key: str) -> str:  # pragma: no cover - exercised via render
        raise KeyError(key)


def build_argv(agent: AgentConfig, context: AgentContext) -> list[str]:
    """Build the argv for one agent invocation.

    The prompt is never interpolated into a shell string: it is delivered by
    stdin, by an argument or by a file, exactly as the configuration says.
    """
    mapping = context.as_mapping()
    argv = [render(agent.command, mapping)]
    for template in agent.args_for_mode(context.mode):
        argv.append(render(template, mapping))
    if agent.prompt_via == "arg":
        prompt = Path(context.prompt_file).read_text(encoding="utf-8")
        argv.append(prompt)
    return argv


def command_summary(argv: list[str]) -> str:
    """A log-safe rendering of an argv (the prompt is never inlined)."""
    return " ".join(shlex.quote(a) for a in argv)


@dataclass
class AgentRun:
    argv: list[str]
    exit_code: int
    stdout: str
    stderr: str
    message: str
    timed_out: bool


def run_agent(
    agent: AgentConfig,
    context: AgentContext,
    cwd: str,
    env: Mapping[str, str] | None = None,
) -> AgentRun:
    """Run the configured agent CLI and collect its real output."""
    argv = build_argv(agent, context)
    run_env = dict(os.environ)
    run_env.update(agent.env)
    if env:
        run_env.update(env)

    prompt_bytes = b""
    if agent.prompt_via == "stdin":
        prompt_bytes = Path(context.prompt_file).read_bytes()

    log_path = Path(context.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    timed_out = False
    try:
        completed = subprocess.run(
            argv,
            input=prompt_bytes if agent.prompt_via == "stdin" else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=run_env,
            timeout=agent.timeout_seconds,
            check=False,
        )
        exit_code = completed.returncode
        stdout = completed.stdout.decode("utf-8", "replace")
        stderr = completed.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = 124
        stdout = (exc.stdout or b"").decode("utf-8", "replace")
        stderr = (exc.stderr or b"").decode("utf-8", "replace") + "\n[tessallite-bot] agent timed out"

    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n===== {context.job_id} :: {agent.name} =====\n")
        handle.write(f"$ {command_summary(argv)}\n")
        if stdout:
            handle.write(stdout)
        if stderr:
            handle.write("\n--- stderr ---\n")
            handle.write(stderr)

    message = stdout
    message_path = Path(context.message_file)
    if agent.message_file and message_path.is_file():
        message = message_path.read_text(encoding="utf-8", errors="replace")

    return AgentRun(
        argv=argv,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        message=message,
        timed_out=timed_out,
    )
