"""Setup-only mode: the web server when there is no valid configuration yet.

It serves the Setup Wizard and its API and nothing else: no coordinator, no
scheduler, no plan or job endpoints.  It is bound to the loopback interface by
the caller (``setup.bootstrap_host``), so the first-run wizard is never
reachable from the network without a token.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .revalidate import require_revalidation
from .routes_setup import router as setup_router

__all__ = ["create_setup_app"]


def create_setup_app(config_path: Path, reason: str, restart: Callable[[], None] | None = None) -> FastAPI:
    app = FastAPI(title="tessallite-bot setup", version="2.0.0")
    app.state.setup = {"config_path": str(config_path), "reason": reason, "restart": restart}
    static_dir = Path(__file__).parent / "static"

    require_revalidation(app)

    @app.middleware("http")
    async def setup_only(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and not path.startswith("/api/setup/"):
            return JSONResponse(
                status_code=503,
                content={"detail": "tessallite-bot is in setup mode: finish the Setup Wizard first"},
            )
        return await call_next(request)

    app.include_router(setup_router)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def index() -> RedirectResponse:
        return RedirectResponse("/setup")

    @app.get("/setup")
    async def setup_page() -> FileResponse:
        return FileResponse(str(static_dir / "setup.html"))

    return app
