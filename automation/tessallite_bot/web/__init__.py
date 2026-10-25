"""Web package for tessallite_bot."""

from .app import create_app
from .server import run_setup_server, run_web_server

__all__ = ["create_app", "run_setup_server", "run_web_server"]
