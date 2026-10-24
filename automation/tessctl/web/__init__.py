"""Web package for tessctl."""

from .app import create_app
from .server import run_web_server

__all__ = ["create_app", "run_web_server"]
