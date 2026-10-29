"""Configuration pages: read and write the configuration file table by table.

The pages and their fields are described in ``data/settings_pages.toml``.  The
file stays the authority: values are read from the file text (so a page shows
exactly what is written), a save merges the form into the existing table (keys
the form does not list are kept as they are; a save that sends one is refused), and every write is validated by the real
loader before it replaces the file (:func:`config_store.save_text`).
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import config_store, saved_plans, team_changes
from ..config import ConfigError
from ..config_sections import AVATARS
from ..content import load_toml
from .routes_bots import avatar_files
from ..coordinator import Coordinator

router = APIRouter(prefix="/api/settings", tags=["settings"])

PAGES_FILE = Path(__file__).resolve().parents[1] / "data" / "settings_pages.toml"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SECRET_MASK = ""


class TableValues(BaseModel):
    values: dict[str, Any]


def pages() -> list[dict[str, Any]]:
    return load_toml(PAGES_FILE)["pages"]


def _sections() -> dict[str, dict[str, Any]]:
    return {s["table"]: s for page in pages() for s in page.get("sections", [])}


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
        "avatars": list(AVATARS),
        # roles a Bot may hold (the Chief of Staff's pinned role is not offered)
        "roles": sorted(name for name, role in cfg.roles.items() if not role.pinned),
    }


def _raw(coordinator: Coordinator) -> tuple[str, dict[str, Any]]:
    source = coordinator.config.source
    text = source.read_text(encoding="utf-8") if source.is_file() else ""
    return text, tomllib.loads(text) if text else {}


def _redact(section: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    for spec in section.get("fields", []):
        if spec["type"] == "secret" and spec["key"] in out:
            out[spec["key"]] = SECRET_MASK
            out[f"{spec['key']}__set"] = True
    return out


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
    return {
        "source": str(coordinator.config.source),
        "ignored_sections": list(coordinator.config.ignored_sections),
        "pages": pages(),
        "options": _options(coordinator),
        "values": values,
    }


def _coerce(spec: dict[str, Any], value: Any) -> Any:
    kind = spec["type"]
    key = spec["key"]
    if kind in ("text", "select", "textarea", "secret"):
        if value is None:
            return None
        text = str(value)
        return text if text.strip() else None
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if value in (None, ""):
            return None
        return str(value).lower() in {"true", "1", "yes", "on"}
    if kind in ("int", "float"):
        if value in (None, ""):
            return None
        try:
            return int(value) if kind == "int" else float(value)
        except (TypeError, ValueError):
            raise ConfigError(f"{spec.get('label', key)} must be a number") from None
    if kind in ("list", "checks"):
        if value in (None, ""):
            return []
        if isinstance(value, str):
            return [line.strip() for line in value.splitlines() if line.strip()]
        return [str(v) for v in value if str(v).strip()]
    if kind == "map":
        if value in (None, ""):
            return None
        if isinstance(value, dict):
            return {str(k): str(v) for k, v in value.items()}
        out = {}
        for line in str(value).splitlines():
            if not line.strip():
                continue
            if "=" not in line:
                raise ConfigError(f"{spec.get('label', key)}: write each line as key = value")
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        return out or None
    if kind == "harness_models":
        # {harness: {"model", "effort"}}; harnesses with neither are left out
        if value in (None, ""):
            return None
        if not isinstance(value, dict):
            raise ConfigError(f"{spec.get('label', key)} must list a model and effort per harness")
        out = {}
        for harness, choice in value.items():
            choice = choice if isinstance(choice, dict) else {}
            kept = {k: str(choice.get(k) or "").strip() for k in ("model", "effort")}
            kept = {k: v for k, v in kept.items() if v}
            if kept:
                out[str(harness)] = kept
        return out or None
    if kind == "json":
        if value in (None, ""):
            return None
        if isinstance(value, dict):
            return value
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{spec.get('label', key)} is not valid JSON: {exc}") from None
        if not isinstance(parsed, dict):
            raise ConfigError(f"{spec.get('label', key)} must be a JSON object")
        return parsed
    raise ConfigError(f"unknown field type {kind!r}")


def _merge(section: dict[str, Any], existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    known = {spec["key"] for spec in section.get("fields", [])}
    unknown = sorted(set(incoming) - known)
    if unknown:
        # refused, not ignored: a save that cannot write a value must not report success
        raise ConfigError(f"this page does not set {', '.join(unknown)}; edit the configuration file "
                          "(Advanced) for that")
    merged = dict(existing)
    for spec in section.get("fields", []):
        key = spec["key"]
        if key not in incoming:
            continue
        value = _coerce(spec, incoming[key])
        if spec["type"] == "secret" and value is None:
            continue  # an empty secret field keeps the stored value
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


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
    # Delete an uploaded picture when its Bot profile is deleted. Keep images outside TOML.
    if table == "operators" and NAME.fullmatch(name):
        for avatar in avatar_files(coordinator.config.source, name).values():
            avatar.unlink(missing_ok=True)
    return result
