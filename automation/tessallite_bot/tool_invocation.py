"""Chief-of-Staff parameter selection for a generic, registered Tool.

This is a *proposal*, never an execution. The LLM chooses typed input values;
the registered contract (not the LLM) decides which parameters are permitted.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .agents import run_agent
from .config import Config
from .models import AgentContext, ConfigError
from .planner import _extract_json
from .tool_registry import ToolDefinition, check_parameters, parameter_prompt


def propose_parameters(
    config: Config, tool: ToolDefinition, task: str, context: dict[str, Any],
) -> dict[str, Any]:
    if not tool.enabled:
        raise ConfigError(f"tool {tool.name!r} is disabled")
    prompt = parameter_prompt(tool, task, context)
    run_id = uuid.uuid4().hex
    folder = config.paths.local_work_dir / "tool-proposals" / run_id
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    prompt_file = folder / "prompt.txt"
    prompt_file.write_text(prompt, encoding="utf-8")
    agent = config.agent(config.planner.agent)
    execution = AgentContext(
        repo=str(folder), mode="read", plan_id="tool-parameters",
        job_id=tool.name, prompt_file=str(prompt_file),
        message_file=str(folder / "message.txt"),
        log_file=str(folder / "planner.log"), plan_file=str(prompt_file),
        sandbox=agent.sandbox_by_mode.get("read", ""),
    )
    result = run_agent(agent, execution, cwd=str(folder))
    if result.exit_code != 0 or result.timed_out:
        raise ConfigError(f"Chief of Staff could not determine {tool.name} inputs (exit {result.exit_code})")
    try:
        answer = _extract_json(result.message)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Chief of Staff returned invalid parameter JSON: {exc}") from None
    if not isinstance(answer, dict):
        raise ConfigError("Chief of Staff did not return a JSON parameter object")
    if "error" in answer:
        raise ConfigError(f"Chief of Staff needs more information: {str(answer['error'])[:400]}")
    # The LLM may return either an object of parameters or {"parameters": {...}}.
    candidate = answer["parameters"] if set(answer) == {"parameters"} else answer
    args = check_parameters(tool, candidate)
    (folder / "proposal.json").write_text(
        json.dumps({"tool": tool.name, "parameters": args}, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return {"tool": tool.name, "parameters": args, "proposal_id": run_id, "executed": False}
