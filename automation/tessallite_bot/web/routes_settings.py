"""Configuration pages: read and write the configuration file table by table.

The pages and their fields are described in ``data/settings_pages.toml``, grouped into the
areas of the Setup page.  A table may appear in several sections; a save accepts the fields of
all of them, so each field is defined once.  The limits table (``/api/settings/limits``) edits
values in their own tables, all in one save.  The file stays the authority: values are read from the file text (so a page shows
exactly what is written), a save merges the form into the existing table (keys
the form does not list are kept as they are; a save that sends one is refused), and every write is validated by the real
loader before it replaces the file (:func:`config_store.save_text`).
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import config_store, saved_plans, team_changes
from ..config import ConfigError
from ..config_sections import AVATARS
from ..settings_schema import PAGES_FILE, pages
from ..settings_schema import coerce as _coerce, merge as _merge, redact as _redact, schema as _schema, sections as _sections
from .routes_bots import avatar_files
from ..coordinator import Coordinator

router = APIRouter(prefix="/api/settings", tags=["settings"])

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class TableValues(BaseModel):
    values: dict[str, Any]


def _review_agents(coordinator: Coordinator) -> list[str]:
    """The harnesses that review: those the review tools name, the loop's default reviewer and the
    Review browser page's listed fallback, as far as they are configured."""
    from ..loop_adapters import settings as loop_settings   # imported late: the loop is heavy

    cfg = coordinator.config
    default = loop_settings().get("review_agent")
    names = {tool.agent or default for tool in cfg.tools.values() if tool.adapter == "gpt_bridge"}
    names.add(default)
    for page in _schema()["pages"]:
        for section in page.get("sections", []):
            if section.get("entries") == "review_agents":
                names.update(section.get("also_agents", []))
    return sorted(n for n in names if n in cfg.agents)


def _options(coordinator: Coordinator) -> dict[str, list[str]]:
    cfg = coordinator.config
    return {
        "agents": sorted(cfg.agents),
        "machines": sorted(cfg.machines),
        "repositories": sorted(cfg.repositories),
        "saved_plans": sorted(cfg.saved_plans),
        "notifications": sorted(cfg.notifications),
        "modes": sorted(cfg.modes),
        "operators": sorted(cfg.operators),
        # the Chief of Staff's harnesses: its own, then those it moves to when limited
        "chief_agents": list(dict.fromkeys((cfg.planner.agent, *cfg.planner.fallback_agents))),
        "avatars": list(AVATARS),
        # roles a Bot may hold (the Chief of Staff's pinned role is not offered)
        "roles": sorted(name for name, role in cfg.roles.items() if not role.pinned),
        # the entry sets a section can be limited to (`entries` in data/settings_pages.toml)
        "review_agents": (review := _review_agents(coordinator)),
        "coding_agents": sorted(set(cfg.agents) - set(review)),
        "review_tools": sorted(name for name, tool in cfg.tools.items() if tool.adapter == "gpt_bridge"),
    }


def _content(coordinator: Coordinator, name: str) -> str:
    """A content section's Markdown: the deployment's copy beside the configuration file, else
    the one in data/."""
    own = coordinator.config.source.parent / name
    shipped = PAGES_FILE.parent / name
    for path in (own, shipped):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return ""


def _raw(coordinator: Coordinator) -> tuple[str, dict[str, Any]]:
    source = coordinator.config.source
    text = source.read_text(encoding="utf-8") if source.is_file() else ""
    return text, tomllib.loads(text) if text else {}


@router.get("")
def get_settings(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    _, data = _raw(coordinator)
    values: dict[str, Any] = {}
    for table, section in _sections().items():
        node = data.get(table) or {}
        if section["kind"] == "collection":
            values[table] = {name: _redact(section, body) for name, body in node.items()}
        else:
            values[table] = _redact(section, node)
    shown = pages()
    for page in shown:
        for section in page.get("sections", []):
            if section["kind"] == "content":
                section["text"] = _content(coordinator, section["file"])
    return {
        "source": str(coordinator.config.source),
        "ignored_sections": list(coordinator.config.ignored_sections),
        "areas": _schema()["areas"],
        "pages": shown,
        "options": _options(coordinator),
        "values": values,
    }


def _save(request: Request, text: str, label: str) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    try:
        outcome = config_store.save_text(coordinator, text, label)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
    return {"success": True, "backup": outcome["backup"]}


def _section(table: str, kinds: tuple[str, ...]) -> dict[str, Any]:
    section = _sections().get(table)
    if section is None or section["kind"] not in kinds:
        raise HTTPException(status_code=404, detail=f"No configuration page edits [{table}] that way")
    return section


@router.put("/{table}")
def put_single(table: str, payload: TableValues, request: Request) -> dict[str, Any]:
    section = _section(table, ("single", "map"))
    coordinator: Coordinator = request.app.state.coordinator
    with coordinator._lock:  # read, change and save as one step
        text, data = _raw(coordinator)
        try:
            if section["kind"] == "map":
                body = _coerce({"key": table, "type": "map", "label": section["title"]}, payload.values) or {}
            else:
                body = _merge(section, data.get(table) or {}, payload.values)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
        return _save(request, config_store.replace_table(text, (table,), body), table)


@router.put("/{table}/{name}")
def put_entry(table: str, name: str, payload: TableValues, request: Request) -> dict[str, Any]:
    section = _section(table, ("collection",))
    if not NAME.match(name):
        raise HTTPException(
            status_code=400,
            detail="Not saved: use only letters, digits, hyphens and underscores in the name",
        )
    coordinator: Coordinator = request.app.state.coordinator
    with coordinator._lock:  # read, change and save as one step
        text, data = _raw(coordinator)
        existing = (data.get(table) or {}).get(name) or {}
        if section.get("fixed_entries") and not existing:
            raise HTTPException(status_code=404, detail=f"Not saved: [{table}.{name}] is not in the configuration, "
                                                        "and this page edits existing entries only")
        try:
            body = _merge(section, existing, payload.values)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
        if table == "operators":
            _keep_previous_name(existing, body)
        if table == "plans":
            check = saved_plans.validate_saved_plan(coordinator.config, {"name": name, **body})
            if not check["ok"]:
                raise HTTPException(
                    status_code=400,
                    detail={"message": "Not saved: the plan is not complete yet.", "issues": check["issues"]},
                )
        return _save(request, config_store.replace_table(text, (table, name), body), f"{table}-{name}")


def _keep_previous_name(existing: dict[str, Any], body: dict[str, Any]) -> None:
    """A renamed Bot keeps its earlier name, so saved plans and schedules that use it still work."""
    old, new = str(existing.get("display_name") or ""), str(body.get("display_name") or "")
    if old and new and old.lower() != new.lower():
        earlier = [n for n in (body.get("previous_names") or []) if n.lower() != new.lower()]
        if old.lower() not in (n.lower() for n in earlier):
            earlier.append(old)
        body["previous_names"] = earlier


@router.delete("/{table}/{name}")
def delete_entry(table: str, name: str, request: Request) -> dict[str, Any]:
    _section(table, ("collection",))
    coordinator: Coordinator = request.app.state.coordinator
    with coordinator._lock:  # read, change and save as one step
        text, data = _raw(coordinator)
        if name not in (data.get(table) or {}):
            raise HTTPException(status_code=404, detail=f"[{table}.{name}] is not in the configuration")
        leaving = None
        if table == "operators" and name in coordinator.config.operators:
            # a Bot leaving hands its waiting work to a similar Bot; work no one can take refuses it
            leaving = team_changes.departure(coordinator, name)
            if leaving["stranded"]:
                raise HTTPException(status_code=409, detail={
                    "message": f"Not deleted: no other Bot can take this work from {leaving['name']}. "
                               "Add or enable a Bot for its project first, or stop the work.",
                    "work": leaving["stranded"]})
        result = _save(request, config_store.replace_table(text, (table, name), None), f"delete-{table}-{name}")
        if leaving is not None:
            result["handed_on"] = team_changes.hand_on(coordinator, leaving, getattr(request.app.state, "loop", None))
    # Delete an uploaded picture when its Bot, machine or harness is deleted. Keep images outside TOML.
    if table in {"operators", "agents", "machines"} and NAME.fullmatch(name):
        kind = {"operators": "bot", "agents": "harness", "machines": "machine"}[table]
        for avatar in avatar_files(coordinator.config.source, name, kind).values():
            avatar.unlink(missing_ok=True)
    return result
