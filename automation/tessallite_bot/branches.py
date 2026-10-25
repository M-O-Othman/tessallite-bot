"""Branch rules: protected branches and dynamic branch names.

This module is copied to every worker host next to ``worker.py``, so it uses
the standard library only.  The same functions decide protection in the
planner's validation, in the coordinator before dispatch and in the worker
before and after the agent runs: there is one rule, applied at every layer.

Protection fails closed.  ``main`` is always protected (owner decision); every
other protected name comes from the configuration and may be a glob pattern
such as ``issue-group-*``.  Writing a protected branch needs two things: a task
mode that allows it, and the repository's ``allow_protected_writes`` naming it.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from typing import Iterable, Mapping

__all__ = [
    "ALWAYS_PROTECTED",
    "BRANCH_PLACEHOLDERS",
    "protected_set",
    "is_protected",
    "protected_write_allowed",
    "slugify",
    "sanitize_ref",
    "render_branch_name",
]

# The owner's rule: main is preserved whatever the configuration says.
ALWAYS_PROTECTED = ("main",)

BRANCH_PLACEHOLDERS = ("plan_id", "job_id", "task", "repository", "date")

_FORBIDDEN_REF_CHARS = re.compile(r"[\s~^:?*\[\\\x00-\x1f\x7f]+")


def protected_set(*groups: Iterable[str] | None) -> tuple[str, ...]:
    """Merge protected names/patterns; ``main`` is always included."""
    merged: list[str] = list(ALWAYS_PROTECTED)
    for group in groups:
        for name in group or ():
            name = str(name).strip()
            if name and name not in merged:
                merged.append(name)
    return tuple(merged)


def is_protected(branch: str | None, patterns: Iterable[str]) -> bool:
    if not branch:
        return False
    return any(fnmatchcase(branch, pattern) for pattern in patterns)


def protected_write_allowed(
    branch: str,
    patterns: Iterable[str],
    allowed: Iterable[str],
    mode_allows_main: bool,
) -> bool:
    """May a job write ``branch``?  Unprotected branches are always writable."""
    if not is_protected(branch, patterns):
        return True
    if not mode_allows_main:
        return False
    return any(fnmatchcase(branch, pattern) for pattern in allowed or ())


def slugify(text: str, max_length: int = 40) -> str:
    """A short, lowercase, hyphenated name derived from free text."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    slug = ""
    for word in words:
        candidate = f"{slug}-{word}" if slug else word
        if len(candidate) > max_length:
            break
        slug = candidate
    return slug or "task"


def sanitize_ref(name: str) -> str:
    """Turn ``name`` into a valid Git branch name (``git check-ref-format``)."""
    name = _FORBIDDEN_REF_CHARS.sub("-", name or "")
    name = name.replace("..", ".").replace("@{", "-")
    parts = []
    for part in name.split("/"):
        part = part.strip(".-")
        while part.endswith(".lock"):
            part = part[: -len(".lock")]
        if part:
            parts.append(part)
    cleaned = "/".join(parts).strip("/")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    if not cleaned or cleaned == "@":
        raise ValueError(f"cannot derive a branch name from {name!r}")
    return cleaned


def render_branch_name(pattern: str, values: Mapping[str, str]) -> str:
    """Render a dynamic branch pattern such as ``bot/{plan_id}-{task}``.

    ``task`` is slugged; ``date`` defaults to today (UTC).  An unknown
    placeholder is an error, never silently emptied.
    """
    mapping = {key: str(values.get(key, "")) for key in BRANCH_PLACEHOLDERS}
    mapping["task"] = slugify(mapping["task"])
    if not mapping["date"]:
        mapping["date"] = datetime.now(timezone.utc).strftime("%Y%m%d")
    try:
        rendered = pattern.format_map(_Strict(mapping))
    except KeyError as exc:
        raise ValueError(
            f"branch pattern {pattern!r} uses unknown placeholder {exc.args[0]!r}; "
            f"available: {', '.join(BRANCH_PLACEHOLDERS)}"
        ) from None
    return sanitize_ref(rendered)


class _Strict(dict):
    def __missing__(self, key: str) -> str:
        raise KeyError(key)
