"""Persistent configuration for the isolated capture viewer.

The captured operations database is replaced on each viewer start. Keep the
user's editable inventory beside it, and never install this adapter on a live
controller. The viewer permits no dispatch, probes or outbound connections.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path

from fastapi.responses import JSONResponse

from .. import settings_schema
from ..config import ConfigError, _cross_validate_fleet, _parse_machines
from ..config_sections import parse_operators
from .routes_settings import NAME, _options


class LocalInventory:
    def __init__(self, path: Path, coordinator, invalidate):
        self.path = path
        self.coord = coordinator
        self.invalidate = invalidate
        self.base = coordinator.config
        self.pages = [
            p
            for p in settings_schema.pages()
            if p["id"] in ("operators", "machines", "setup")
        ]
        self.sections = {
            p["id"]: next(s for s in p["sections"] if s.get("table") == p["id"])
            for p in self.pages
            if p["id"] in ("operators", "machines")
        }
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS inventory (kind TEXT, name TEXT, body TEXT NOT NULL, "
                "PRIMARY KEY(kind, name))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS avatars (kind TEXT, name TEXT, media TEXT NOT NULL, "
                "picture BLOB NOT NULL, PRIMARY KEY(kind, name))"
            )
            # Import only display metadata. No live connection details or source paths.
            for kind, keys in (
                (
                    "operators",
                    (
                        "display_name",
                        "machine",
                        "allowed_harnesses",
                        "preferred_harness",
                        "avatar",
                        "roles",
                    ),
                ),
                ("machines", ("enabled", "agents", "capabilities")),
            ):
                for name, item in getattr(self.base, kind).items():
                    record = asdict(item)
                    body = {key: record[key] for key in keys}
                    db.execute(
                        "INSERT OR IGNORE INTO inventory VALUES(?,?,?)",
                        (kind, name, json.dumps(body)),
                    )
            self.coord.config = self._config(self._values(db))

    def picture(self, kind, name):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT media,picture FROM avatars WHERE kind=? AND name=?", (kind, name)).fetchone()

    def set_picture(self, kind, name, picture):
        with closing(sqlite3.connect(self.path)) as db, db:
            if picture:
                db.execute("INSERT OR REPLACE INTO avatars VALUES(?,?,?,?)", (kind, name, *picture))
            else:
                db.execute("DELETE FROM avatars WHERE kind=? AND name=?", (kind, name))

    def _values(self, db):
        values = {kind: {} for kind in self.sections}
        for kind, name, body in db.execute(
            "SELECT kind,name,body FROM inventory ORDER BY rowid"
        ):
            values[kind][name] = json.loads(body)
        return values

    def _config(self, values):
        machines = _parse_machines(values["machines"])
        for name, machine in machines.items():
            unknown = set(machine.agents) - self.base.agents.keys()
            if unknown:
                raise ConfigError(
                    f"Unknown harnesses on {name}: {', '.join(sorted(unknown))}"
                )
            original = self.base.machines.get(name)
            # Preserve project membership without treating any submitted path
            # as a local checkout, or any address as an execution target.
            checkouts = machine.checkouts or (original.checkouts if original else {})
            machines[name] = replace(
                machine,
                local=False,
                ssh=None,
                ssh_user=None,
                ssh_options=(),
                repo=None,
                worktree_root=None,
                checkouts={
                    key: str(self.path.parent / "offline" / name / key)
                    for key in checkouts
                },
                max_jobs=original.max_jobs if original else None,
            )
        config = replace(
            self.base, machines=machines, operators=parse_operators(values["operators"])
        )
        _cross_validate_fleet(config)
        return config

    def settings(self):
        with self.coord._lock, closing(sqlite3.connect(self.path)) as db:
            options = _options(self.coord)
            return {
                "pages": self.pages,
                "options": {
                    k: options[k]
                    for k in ("agents", "coding_agents", "machines", "roles", "avatars")
                },
                "values": self._values(db),
            }

    def save(self, kind, name, body):
        if kind not in self.sections or not NAME.fullmatch(name):
            raise ConfigError("Invalid machine or agent ID.")
        if not isinstance(body, dict) or not isinstance(body.get("values"), dict):
            raise ConfigError("Expected configuration fields.")
        with self.coord._lock, closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                values = self._values(db)
                existing = values[kind].get(name)
                if body.get("create") and existing is not None:
                    raise ConfigError("This ID is already in use.")
                record = settings_schema.merge(
                    self.sections[kind], existing or {}, body["values"]
                )
                values[kind][name] = record
                updated = self._config(values)
                db.execute(
                    "INSERT INTO inventory VALUES(?,?,?) ON CONFLICT(kind,name) "
                    "DO UPDATE SET body=excluded.body",
                    (kind, name, json.dumps(record)),
                )
            self.coord.config = updated
            self.invalidate()

    async def handle(self, request):
        if request.method == "GET" and request.url.path == "/api/settings":
            return JSONResponse(self.settings())
        parts = request.url.path.split("/")
        if (
            request.method != "PUT"
            or len(parts) != 5
            or parts[1:3] != ["api", "settings"]
        ):
            return JSONResponse(
                {"detail": "Only local inventory edits are allowed."}, status_code=405
            )
        if request.headers.get("origin") != str(request.base_url).rstrip("/"):
            return JSONResponse(
                {"detail": "Open the editor on this viewer."}, status_code=403
            )
        try:
            self.save(parts[3], parts[4], await request.json())
        except (ConfigError, ValueError, TypeError) as error:
            return JSONResponse({"detail": str(error)}, status_code=400)
        return JSONResponse({"success": True})
