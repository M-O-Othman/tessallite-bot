"""The Setup page's schema (data/settings_pages.toml) and how a form's values become table values.

Shared by the Setup page's save routes and the guided first run (setup.py), so each field is
coerced and checked the same way wherever it is saved.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import ConfigError
from .content import load_toml

__all__ = ["PAGES_FILE", "SECRET_MASK", "coerce", "merge", "pages", "redact", "schema", "sections"]

PAGES_FILE = Path(__file__).resolve().parent / "data" / "settings_pages.toml"
SECRET_MASK = ""


def schema() -> dict[str, Any]:
    return load_toml(PAGES_FILE)


def pages() -> list[dict[str, Any]]:
    """The pages, with a ``same_fields_as`` section given that page's fields for its table."""
    out = schema()["pages"]
    by_id = {page["id"]: page for page in out}
    for page in out:
        for section in page.get("sections", []):
            source = section.get("same_fields_as")
            if source:
                origin = next(s for s in by_id[source]["sections"] if s.get("table") == section["table"])
                for key in ("fields", "preview", "placeholders"):
                    if key in origin:
                        section.setdefault(key, origin[key])
    return out


def sections() -> dict[str, dict[str, Any]]:
    """Each table with the fields of every section that shows it (a save accepts all of them).
    A collection takes new entries unless every section of it edits existing entries only."""
    out: dict[str, dict[str, Any]] = {}
    for page in pages():
        for section in page.get("sections", []):
            table = section.get("table")
            if not table:
                continue
            if table not in out:
                out[table] = {**section, "fields": list(section.get("fields", []))}
                continue
            merged = out[table]
            known = {f["key"] for f in merged["fields"]}
            merged["fields"] += [f for f in section.get("fields", []) if f["key"] not in known]
            merged["fixed_entries"] = bool(merged.get("fixed_entries")) and bool(section.get("fixed_entries"))
    return out


def redact(section: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    for spec in section.get("fields", []):
        if spec["type"] == "secret" and spec["key"] in out:
            out[spec["key"]] = SECRET_MASK
            out[f"{spec['key']}__set"] = True
    return out


def coerce(spec: dict[str, Any], value: Any) -> Any:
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


def merge(section: dict[str, Any], existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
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
        value = coerce(spec, incoming[key])
        if spec["type"] == "secret" and value is None:
            continue  # an empty secret field keeps the stored value
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged
