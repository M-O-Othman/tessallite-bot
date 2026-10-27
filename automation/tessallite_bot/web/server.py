"""Web server runner for tessallite_bot."""

from __future__ import annotations

import logging
import re
import socket
import uvicorn

from ..config import Config
from ..coordinator import Coordinator
from .app import create_app


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class RedactToken(logging.Filter):
    """Keep the access token out of the access log (the log stream carries it in its URL)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"token=[^&\s]+", "token=[redacted]", a) if isinstance(a, str) else a
                                for a in record.args)
        return True


def run_web_server(
    config: Config,
    host: str | None = None,
    port: int | None = None,
    coordinator: Coordinator | None = None,
) -> None:
    """Start the Uvicorn web server hosting the tessallite-bot API and dashboard."""
    chosen_host = host or config.web.host or "127.0.0.1"
    chosen_port = port or config.web.port or 8123

    if chosen_host not in LOOPBACK and not config.web.token:
        raise SystemExit(
            f"Refusing to serve on {chosen_host} without an access token: set [web].token_env in "
            f"{config.source} and put the token in the .env next to it, or bind to 127.0.0.1."
        )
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
    if config.ignored_sections:
        print(f"  Not read      : {', '.join(config.ignored_sections)} (no effect; see Settings)")
    print("=" * 64)

    logging.getLogger("uvicorn.access").addFilter(RedactToken())
    server = uvicorn.Server(uvicorn.Config(
        app,
        host=chosen_host,
        port=chosen_port,
        log_level="info",
        access_log=True,
    ))
    app.state.server = server   # a clean restart ends it from inside (no signal: see app.py)
    server.run()
    if app.state.exit_status:
        # a clean restart (tessallite-bot service drain --restart): the supervisor starts it again
        raise SystemExit(app.state.exit_status)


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
