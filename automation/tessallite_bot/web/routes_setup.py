"""Guided setup routes, shared by setup-only (bootstrap) mode and normal mode.

In bootstrap mode ``app.state.setup`` holds the target configuration path and
there is no coordinator.  In normal mode the wizard edits the running
configuration through the same validated writer as the configuration pages.
"""

from __future__ import annotations

import threading
import tomllib
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import config_store, settings_schema, setup
from ..config import ConfigError, _default_env_path

_bootstrap_lock = threading.Lock()
router = APIRouter(prefix="/api/setup", tags=["setup"])


class Draft(BaseModel):
    draft: dict[str, Any]
    # the draft the page started from (GET /state); a save made from older settings is refused
    base: dict[str, Any] | None = None


class Check(Draft):
    project: str = ""
    routine: str = ""


class MachineTest(BaseModel):
    machine: dict[str, Any]


def _context(request: Request) -> tuple[bool, Path, str]:
    """(bootstrap?, configuration path, current text)."""
    state = getattr(request.app.state, "setup", None)
    if state is not None:
        path = Path(state["config_path"])
        return True, path, path.read_text(encoding="utf-8") if path.is_file() else ""
    coordinator = request.app.state.coordinator
    path = coordinator.config.source
    return False, path, path.read_text(encoding="utf-8")


@router.get("/state")
def get_state(request: Request) -> dict[str, Any]:
    bootstrap, path, text = _context(request)
    try:
        draft = setup.draft_from_config(text) if text.strip() and not bootstrap else setup.draft_from_config("")
    except Exception:  # an unreadable file starts the wizard empty; it is backed up on save
        draft = setup.draft_from_config("")
    if bootstrap:
        # Use the same web defaults the first save would inherit. Do not import any
        # example repositories, workers, provider choices or token settings.
        defaults = setup.draft_from_config(setup.EXAMPLE_FILE.read_text(encoding="utf-8"))
        draft["web"] = {key: defaults["web"][key] for key in ("host", "port", "background_tick")
                        if key in defaults["web"]}
    state = getattr(request.app.state, "setup", None) or {}
    try:
        options = setup.options(text if not bootstrap else "")
    except Exception:  # as above: an unreadable file offers the shipped choices
        options = setup.options("")
    return {
        "mode": "bootstrap" if bootstrap else "configured",
        "reason": state.get("reason", ""),
        "config_path": str(path),
        "steps": setup.steps(),
        "options": options,
        "draft": draft,
    }


@router.post("/check")
def post_check(payload: Check, request: Request) -> dict[str, Any]:
    bootstrap, path, text = _context(request)
    stale = None if bootstrap else setup.outdated(text, payload.base)
    if stale:
        return {"ok": False, "error": stale, "summary": "", "warnings": []}
    try:
        candidate = setup.build_text(text, payload.draft, bootstrap)
    except ConfigError as exc:
        return {"ok": False, "error": str(exc), "summary": "", "warnings": []}
    return setup.check(candidate, path.parent if path.parent.is_dir() else Path.cwd(),
                       project=payload.project, routine=payload.routine)


@router.post("/test-machine")
def post_test_machine(payload: MachineTest, request: Request) -> dict[str, Any]:
    """``machine`` is the Machines form's values and its ``id``, read as a save would read them."""
    _context(request)
    values = dict(payload.machine)
    name = str(values.pop("id", "") or "")
    try:
        machine = settings_schema.merge(settings_schema.sections()["machines"], {}, values)
    except ConfigError as exc:
        return {"ok": False, "output": "", "error": str(exc)}
    commands = {name: body.get("command", name) for name, body in setup.harness_templates().items()}
    return setup.test_machine({"id": name, **machine}, commands)


def _restart_later(request: Request) -> None:
    restart: Callable[[], None] | None = request.app.state.setup.get("restart")
    if restart is not None:
        threading.Timer(0.8, restart).start()


@router.post("/save")
def post_save(payload: Draft, request: Request) -> dict[str, Any]:
    bootstrap, path, text = _context(request)
    stale = None if bootstrap else setup.outdated(text, payload.base)
    if stale:
        raise HTTPException(status_code=409, detail=f"Not saved: {stale}")
    try:
        candidate = setup.build_text(text, payload.draft, bootstrap)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
    result = setup.check(candidate, path.parent if path.parent.is_dir() else Path.cwd())
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=f"Not saved: {result['error']}")
    # Validation can run alongside reads. Recheck the exact source under the writer
    # lock before any side effect, including token creation and backup.
    lock = _bootstrap_lock if bootstrap else request.app.state.coordinator._lock
    with lock:
        if _context(request)[2] != text:
            raise HTTPException(status_code=409, detail="Settings changed during validation. Reload before saving.")
        token_env = (tomllib.loads(candidate).get("web") or {}).get("token_env")
        token_created = bool(token_env) and setup.ensure_token(token_env, _default_env_path())
        if bootstrap:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file():  # an invalid earlier file is kept beside the new one
                path.with_name(path.name + ".before-setup").write_text(text, encoding="utf-8")
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(candidate, encoding="utf-8")
            temp.chmod(0o600)
            temp.replace(path)
            _restart_later(request)
            return {"success": True, "restarting": True, "token_created": token_created, **result}
        try:
            outcome = config_store.save_text(request.app.state.coordinator, candidate, "setup")
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
        return {"success": True, "restarting": False, "backup": outcome["backup"], "token_created": token_created, **result}
