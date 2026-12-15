"""VM 1's test infrastructure for the fleet board: deploy machine, test stack, Windows testing.

Owner, 21 Nov 2026: "add the deployment, stack testing and windows testing to the fleet board".

Read only, like test_queue:

* the Deploy machine: the disk it shares with VM 1 (statvfs of the shared folder, which is on the
  same volume as Deploy's images) and the containers running there (Docker API on the compose
  network, ``TESSALLITE_DEPLOY_DOCKER_URL``; GET only);
* the test stack: ``stack.json``, written by ``/shared/bin/test-stack`` at every step through
  ``infra-note`` (deploy/oracle-vm1), checked against the stack's containers on the machine it
  names in ``where``: the Deploy machine, or a test machine (its Docker socket as VM 1 sees it,
  ``TESSALLITE_<MACHINE>_DOCKER``; deploy/oracle-vm1/README.md);
* Windows testing: ``windows.json``, written by ``/shared/bin/excel-harness`` (link, session,
  harness, last install and run). The link is asked again (``excel-harness status`` on the
  machine with the ``windows-excel`` capability) when the record is older than
  ``TESSALLITE_WINDOWS_STATUS_SECONDS``, in the background, one at a time.

The record folder is ``TESSALLITE_TEST_INFRA_DIR``; without it the board shows none of this.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import shutil
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["status", "infra_dir"]

STACK_PROJECT = "infra"            # every test stack's compose project (deploy/oracle-vm1/test-stack)
BUILDER_PREFIX = "buildx_buildkit_"   # the image builder: it stays up between builds
DOCKER_CACHE_SECONDS = 20
STATUS_COMMAND = "/shared/bin/excel-harness status"

_docker_cache: dict[str, dict[str, Any]] = {}
_refresh = threading.Lock()


def infra_dir() -> Path | None:
    value = os.environ.get("TESSALLITE_TEST_INFRA_DIR", "").strip()
    return Path(value) if value else None


def _read(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _age_seconds(stamp: str) -> float | None:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds()
    except (TypeError, ValueError):
        return None


class _UnixHTTP(http.client.HTTPConnection):
    """HTTP over a Docker socket file (a test machine's Docker as VM 1 sees it)."""

    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def _list(machine: str) -> bytes | None:
    if machine != "deploy":
        path = os.environ.get(f"TESSALLITE_{machine.upper()}_DOCKER", "").strip()
        if not path:
            return None
        conn = _UnixHTTP(path, timeout=3)
        try:
            conn.request("GET", "/containers/json")
            response = conn.getresponse()
            return response.read() if response.status == 200 else None
        finally:
            conn.close()
    url = os.environ.get("TESSALLITE_DEPLOY_DOCKER_URL", "").strip().rstrip("/")
    if not url:
        return None
    with urllib.request.urlopen(url + "/containers/json", timeout=3) as response:
        return response.read()


def _containers(machine: str = "deploy") -> list[dict[str, str]] | None:
    """A machine's running containers, or None when it does not answer (cached briefly)."""
    cached = _docker_cache.get(machine)
    if cached and time.monotonic() - cached["at"] < DOCKER_CACHE_SECONDS:
        return cached["value"]
    try:
        body = _list(machine)
        value = None if body is None else [{
            "name": (row.get("Names") or ["?"])[0].lstrip("/"),
            "project": (row.get("Labels") or {}).get("com.docker.compose.project", ""),
            "status": row.get("Status", ""),
        } for row in json.loads(body.decode())]
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        value = None
    _docker_cache[machine] = {"at": time.monotonic(), "value": value}
    return value


def _deploy(folder: Path, containers: list[dict[str, str]] | None, stack: dict[str, Any]) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(folder)
        disk = {"disk_used_pct": round(usage.used * 100 / usage.total), "disk_free_gb": round(usage.free / 2**30, 1)}
    except OSError:
        disk = {}
    return {**disk, "answered": containers is not None,
            # images are built only by a stack deploy (test-stack up holds the whole machine)
            "building": stack.get("state") == "building" and stack.get("step") == "deploy",
            "containers": [c for c in containers or [] if not c["name"].startswith(BUILDER_PREFIX)]}


def _stack(folder: Path, deploy_containers: list[dict[str, str]] | None) -> dict[str, Any]:
    record: dict[str, Any] = _read(folder / "stack.json")
    record["where"] = record.get("where") or "deploy"
    containers = deploy_containers if record["where"] == "deploy" else _containers(record["where"])
    mine = [c for c in containers or [] if c["project"] == STACK_PROJECT]
    record["containers_up"] = len(mine)
    record["containers_unhealthy"] = sum(1 for c in mine if "unhealthy" in c["status"])
    # a stack recorded as up whose containers are gone was removed some other way
    if containers is not None and record.get("state") == "up" and not mine:
        record["state"] = "gone"
    return record


def _ask_windows(coordinator: "Coordinator") -> None:
    machine = next((m for m in coordinator.config.machines.values() if "windows-excel" in m.capabilities), None)
    if machine is None or not _refresh.acquire(blocking=False):
        return

    def run() -> None:
        try:
            coordinator._run_remote(machine, STATUS_COMMAND, timeout=60)   # excel-harness records the answer
        finally:
            _refresh.release()

    threading.Thread(target=run, name="windows-status", daemon=True).start()


def _windows(folder: Path, coordinator: "Coordinator | None") -> dict[str, Any]:
    record: dict[str, Any] = _read(folder / "windows.json")
    every = float(os.environ.get("TESSALLITE_WINDOWS_STATUS_SECONDS", "600") or 600)
    age = _age_seconds(record.get("checked", ""))
    if coordinator is not None and every > 0 and (age is None or age > every) and record.get("run_state") != "running":
        _ask_windows(coordinator)
    return record


def _hosts(folder: Path, containers: list[dict[str, str]] | None, stack: dict[str, Any]) -> list[dict[str, Any]]:
    """Group running Compose services by actual host and project, including parallel deployments."""
    hosts = {"deploy": containers}
    records = [stack]
    for path in sorted((folder / "stacks").glob("*.json")):
        record = _read(path)
        if record.get("where") and record.get("project"):
            records.append({key: record[key] for key in ("where", "project", "branch", "commit", "step",
                            "state", "updated", "check", "who") if key in record})
    for record in records:
        machine = record["where"]
        if machine not in hosts:
            hosts[machine] = _containers(machine)
    result = []
    for name, services in hosts.items():
        groups = {}
        for record in records:
            if record["where"] == name and record.get("state"):
                project = record.get("project") or STACK_PROJECT
                groups[project] = {**record, "project": project, "services": []}
        for service in services or []:
            project = service["project"]
            if project:
                groups.setdefault(project, {"project": project, "services": []})["services"].append(service)
        result.append({"name": name, "answered": services is not None, "stacks": list(groups.values())})
    return result


def status(coordinator: "Coordinator | None" = None, folder: Path | None = None) -> dict[str, Any] | None:
    """{"deploy": ..., "stack": ..., "windows": ...} or None when no record folder is configured."""
    folder = folder or infra_dir()
    if folder is None:
        return None
    containers = _containers()
    stack = _stack(folder, containers)
    return {"deploy": _deploy(folder, containers, stack), "stack": stack, "windows": _windows(folder, coordinator),
            "hosts": _hosts(folder, containers, stack)}
