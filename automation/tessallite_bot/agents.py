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
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

try:  # package import
    from .models import AgentConfig, AgentContext, ConfigError
except ImportError:  # standalone copy on a worker host
    from models import AgentConfig, AgentContext, ConfigError  # type: ignore

__all__ = ["render", "build_argv", "run_agent", "AgentRun", "args_with_model", "harness_model"]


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


def args_with_model(agent: AgentConfig, mode: str, model: str = "", effort: str = "") -> list[str]:
    """The harness arguments for a mode, with a Bot's own model and effort inserted."""
    args = list(agent.args_for_mode(mode))
    extra: list[str] = []
    if model:
        extra += [t.replace("{model}", model) for t in agent.model_args]
    if effort:
        extra += [t.replace("{effort}", effort) for t in agent.effort_args]
    at = max(0, min(agent.model_position, len(args)))
    return args[:at] + extra + args[at:]


def harness_model(agent: AgentConfig) -> str:
    """The model a harness's own arguments name, found by its ``model_args`` flag; '' when none."""
    template = list(agent.model_args)
    if "{model}" not in template or template.index("{model}") == 0:
        return ""
    flag = template[template.index("{model}") - 1]
    args = list(agent.args)
    return args[args.index(flag) + 1] if flag in args[:-1] else ""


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
    provider_line: str = ""
    paused_seconds: float = 0.0   # time the limit stood still (``run_agent``'s ``paused``)


def run_agent(
    agent: AgentConfig,
    context: AgentContext,
    cwd: str,
    env: Mapping[str, str] | None = None,
    *,
    grace_seconds: float | None = None,
    paused: Callable[[], bool] | None = None,
) -> AgentRun:
    """Run the configured agent CLI and collect its real output.

    The agent runs in its own process group.  When it runs out of time the whole group ends, with
    every command the agent started: TERM, then KILL after ``grace_seconds`` (at once without
    one).  While ``paused()`` is true the time does not count against the agent's limit."""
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

    # The output is written to the log as it arrives, so a running job can be
    # followed; it is also kept in memory for the result.
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    timed_out = False
    held = [0.0]
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n===== {context.job_id} :: {agent.name} =====\n")
        handle.write(f"$ {command_summary(argv)}\n")
        handle.flush()
        lock = threading.Lock()

        def pump(stream, parts: list[str], prefix: str) -> None:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", "replace")
                parts.append(line)
                with lock:
                    handle.write(prefix + line)
                    handle.flush()
            stream.close()

        try:
            process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE if agent.prompt_via == "stdin" else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=run_env,
                # owner, 15 Dec 2026: a merge that ran out of time left its test request queued
                start_new_session=True,
            )
        except OSError as exc:
            handle.write(f"[tessallite-bot] cannot start the agent: {exc}\n")
            return AgentRun(argv=argv, exit_code=127, stdout="", stderr=str(exc), message="", timed_out=False)
        readers = [
            threading.Thread(target=pump, args=(process.stdout, stdout_parts, ""), daemon=True),
            threading.Thread(target=pump, args=(process.stderr, stderr_parts, "[stderr] "), daemon=True),
        ]
        for reader in readers:
            reader.start()
        if agent.prompt_via == "stdin":
            try:
                process.stdin.write(prompt_bytes)
                process.stdin.close()
            except BrokenPipeError:
                pass
        try:
            exit_code = _wait(process, agent.timeout_seconds, paused, held)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop_group(process, grace_seconds)
            exit_code = 124
        for reader in readers:
            reader.join(timeout=10)
        if timed_out:
            with lock:
                handle.write("\n[tessallite-bot] agent timed out\n")

    stdout = "".join(stdout_parts)
    stderr = "".join(stderr_parts) + ("\n[tessallite-bot] agent timed out" if timed_out else "")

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
        paused_seconds=held[0],
    )


PAUSE_CHECK_SECONDS = 15.0   # how often a run with a time limit asks whether its clock stands still


def _wait(process: subprocess.Popen, timeout: float | None, paused: Callable[[], bool] | None,
          held: list[float]) -> int:
    """Wait for the agent until ``timeout``; each check that finds ``paused()`` true moves the end
    on by the time since the last check, and adds it to ``held[0]`` (owner, 15 Dec 2026: "test are
    slow so make sure the fixers do not time up": a fix's tests waited in the test queue for the
    time the fix was given)."""
    if not timeout or paused is None:
        return process.wait(timeout=timeout)
    end = time.monotonic() + timeout
    while True:
        left = end - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        began = time.monotonic()
        try:
            return process.wait(timeout=min(left, PAUSE_CHECK_SECONDS))
        except subprocess.TimeoutExpired:
            if paused():
                spent = time.monotonic() - began
                end += spent
                held[0] += spent


def _stop_group(process: subprocess.Popen, grace_seconds: float | None) -> None:
    """End a timed-out agent's process group: TERM, so a command can end what it started (a test
    request leaves the queue), then KILL whatever is left after the grace."""
    group = process.pid
    if grace_seconds:
        try:
            os.killpg(group, signal.SIGTERM)
        except OSError:
            pass
        deadline = time.monotonic() + grace_seconds
        while time.monotonic() < deadline:
            process.poll()   # a stopped agent left unreaped still counts as one of its group
            try:
                os.killpg(group, 0)
            except OSError:
                break   # the whole group has ended
            time.sleep(0.2)
    try:
        os.killpg(group, signal.SIGKILL)
    except OSError:
        pass
    process.kill()
    process.wait()
