"""GPT review bridge.

The bridge is a thin, configuration-driven wrapper around whatever review
entry point the operator has installed.  It never invents a review prompt,
never adjudicates severity and never treats missing output as an approving
review: empty or absent output is reported as ``BLOCKED``.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import GptConfig

__all__ = ["GptOutcome", "run_gpt_review"]


@dataclass
class GptOutcome:
    state: str  # DONE | BLOCKED | FAILED
    exit_code: int
    output_path: str
    output_bytes: int
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "exit_code": self.exit_code,
            "output_path": self.output_path,
            "output_bytes": self.output_bytes,
            "error": self.error,
        }


def _render(template: str, values: dict[str, str]) -> str:
    try:
        return template.format_map(values)
    except KeyError as exc:
        raise KeyError(
            f"gpt template {template!r} refers to unknown placeholder {exc.args[0]!r}"
        ) from None


def run_gpt_review(
    config: GptConfig,
    prompt_text: str,
    output_path: Path,
    cwd: str | None = None,
    extra_values: dict[str, str] | None = None,
) -> GptOutcome:
    """Invoke the configured review tool with the user's exact text."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    prompt_file = output_path.with_suffix(output_path.suffix + ".prompt.txt")
    prompt_file.write_text(prompt_text, encoding="utf-8")

    values = {
        "prompt": prompt_text,
        "prompt_file": str(prompt_file),
        "out": str(output_path),
        "output": str(output_path),
    }
    if extra_values:
        values.update(extra_values)

    argv = [_render(config.command, values)]
    for template in config.args:
        argv.append(_render(template, values))

    stdin_data: bytes | None = None
    if config.prompt_via == "stdin":
        stdin_data = prompt_text.encode("utf-8")
    elif config.prompt_via == "arg":
        argv.append(prompt_text)

    try:
        completed = subprocess.run(
            argv,
            input=stdin_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            timeout=config.timeout_seconds,
            check=False,
        )
        exit_code = completed.returncode
        stdout = completed.stdout.decode("utf-8", "replace")
        stderr = completed.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return GptOutcome(
            state="FAILED",
            exit_code=124,
            output_path=str(output_path),
            output_bytes=0,
            error=f"review tool timed out after {config.timeout_seconds}s",
        )
    except FileNotFoundError as exc:
        return GptOutcome(
            state="BLOCKED",
            exit_code=127,
            output_path=str(output_path),
            output_bytes=0,
            error=f"review tool not available: {exc}",
        )

    if not output_path.is_file():
        output_path.write_text(stdout, encoding="utf-8")
    output_bytes = output_path.stat().st_size

    if exit_code != 0:
        return GptOutcome(
            state="FAILED",
            exit_code=exit_code,
            output_path=str(output_path),
            output_bytes=output_bytes,
            error=stderr.strip()[-2000:] or f"review tool exited with code {exit_code}",
        )
    if output_bytes == 0:
        return GptOutcome(
            state="BLOCKED",
            exit_code=exit_code,
            output_path=str(output_path),
            output_bytes=0,
            error="review tool produced no output; an empty review is not an approval",
        )
    return GptOutcome(
        state="DONE",
        exit_code=exit_code,
        output_path=str(output_path),
        output_bytes=output_bytes,
    )
