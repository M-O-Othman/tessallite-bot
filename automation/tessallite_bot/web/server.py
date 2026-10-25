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
