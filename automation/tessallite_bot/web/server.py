"""Web server runner for tessallite_bot."""

from __future__ import annotations

import socket
import uvicorn

from ..config import Config
from ..coordinator import Coordinator
from .app import create_app


def run_web_server(
    config: Config,
    host: str | None = None,
    port: int | None = None,
    coordinator: Coordinator | None = None,
) -> None:
    """Start the Uvicorn web server hosting the tessallite-bot API and dashboard."""
    chosen_host = host or config.web.host or "127.0.0.1"
    chosen_port = port or config.web.port or 8123

    app = create_app(config, coordinator)
    hostname = socket.gethostname()

    print("=" * 64)
    print("  Tessallite Workplan Orchestrator — Web Service")
    print("=" * 64)
    print(f"  Configuration : {config.source}")
    print(f"  Database      : {config.paths.database}")
    print(f"  Plans Dir     : {config.paths.plans_dir}")
    print(f"  Binding       : http://{chosen_host}:{chosen_port}")
    print(f"  Local Access  : http://localhost:{chosen_port}")
    if chosen_host not in {"127.0.0.1", "localhost"}:
        print(f"  Network Host  : http://{hostname}:{chosen_port}")
    auth_status = "Enabled (Token required)" if config.web.token else "Open (Local Network / No Token)"
    print(f"  Authentication: {auth_status}")
    print("=" * 64)

    uvicorn.run(
        app,
        host=chosen_host,
        port=chosen_port,
        log_level="info",
        access_log=True,
    )


def run_setup_server(config_path, reason: str, host: str | None, port: int | None, argv: list[str]) -> None:
    """Setup-only mode: the wizard on the loopback interface; restarts into normal mode after saving."""
    import os
    import sys

    from ..setup import bootstrap_host
    from .setup_app import create_setup_app

    chosen_host = bootstrap_host(host)
    chosen_port = port or 8123

    def restart() -> None:
        # replace this process with the same command, now that a configuration exists
        os.execv(sys.executable, [sys.executable, "-m", "tessallite_bot", *argv])

    print("=" * 64)
    print("  tessallite-bot — setup mode")
    print("=" * 64)
    print(f"  No usable configuration: {reason}")
    print(f"  Configuration file : {config_path}")
    print(f"  Open the Setup Wizard: http://{chosen_host}:{chosen_port}/setup")
    if host and host != chosen_host:
        print(f"  (setup mode listens on {chosen_host} only, not {host}; use an SSH tunnel from another machine)")
    print("  No coordinator or scheduler runs until setup is saved.")
    print("=" * 64)
    uvicorn.run(create_setup_app(config_path, reason, restart), host=chosen_host, port=chosen_port, log_level="info")
