"""Setup, Loop, Limits and pacing: every limit, timeout and interval in one table.

Owner, 20 Nov 2026 (questions_setup-pages.md, Q3 and Q9): one editable table; each value stays in
the table the bot reads it from.  The rows come from the ``limits`` section of
``data/settings_pages.toml``; they are also the only keys this route may write.  A save applies
every change to the file text and saves once, so the loader validates them together and one
backup is taken.  Registered before the settings router, whose ``PUT /{table}`` would otherwise
take ``/limits``.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import config_store
from ..config import ConfigError
from ..config_sections import WATCH_DEFAULTS_FILE
from ..content import load_toml
from ..coordinator import Coordinator
from ..settings_schema import coerce, pages
from .routes_settings import _raw, _save

router = APIRouter(prefix="/api/settings/limits", tags=["settings"])


class LimitChange(BaseModel):
    table: str
    name: str | None = None
    key: str
    value: Any = None


class LimitChanges(BaseModel):
    changes: list[LimitChange]


def _section() -> dict[str, Any]:
    return next(s for page in pages() for s in page.get("sections", []) if s["kind"] == "limits")


def rows(coordinator: Coordinator) -> list[dict[str, Any]]:
    """The table's rows with their current values; a row for every entry where it says so."""
    _, data = _raw(coordinator)
    watch_defaults = load_toml(WATCH_DEFAULTS_FILE)["limits"]
    out = []
    for row in _section()["rows"]:
        if "fixed" in row:
            out.append(dict(row))
            continue
        node = data.get(row["table"]) or {}
        if row.get("entry") == "*":
            for name, body in sorted(node.items()):
                if isinstance(body, dict):
                    out.append({**row, "name": name, "value": body.get(row["key"])})
        else:
            out.append({**row, "value": node.get(row["key"]),
                        "default": watch_defaults.get(row["key"]) if row["table"] == "watch" else None})
    return out


@router.get("")
def get_limits(request: Request) -> dict[str, Any]:
    return {"title": _section()["title"], "rows": rows(request.app.state.coordinator)}


@router.put("")
def put_limits(payload: LimitChanges, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    with coordinator._lock:   # read, change and save as one step
        allowed = {(r["table"], r.get("name"), r["key"]): r for r in rows(coordinator) if "fixed" not in r}
        text, _ = _raw(coordinator)
        try:
            for change in payload.changes:
                row = allowed.get((change.table, change.name, change.key))
                if row is None:
                    raise ConfigError(f"{change.table}.{change.name + '.' if change.name else ''}{change.key} "
                                      "is not a limit this table sets")
                value = coerce({"key": change.key, "type": row["type"], "label": row["label"]}, change.value)
                path = (change.table, change.name) if change.name else (change.table,)
                body = dict(config_store.read_table(text, path) or {})
                if value is None:
                    body.pop(change.key, None)
                else:
                    body[change.key] = value
                text = config_store.replace_table(text, path, body)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
        if not payload.changes:
            return {"success": True, "backup": None}
        return _save(request, text, "limits")
