"""FastAPI application factory for tessallite_bot."""

from __future__ import annotations

import asyncio
import logging
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import Config
from ..coordinator import Coordinator
from .. import narrator
from ..loop_driver import LoopDriver
from .routes_bots import router as bots_router
from .routes_chat import router as chat_router
from .routes_conversation import router as conversation_router
from .routes_operations import router as operations_router
from .routes_plans import router as plans_router
from .routes_saved import router as saved_router
from .routes_scenarios import router as scenarios_router
from .routes_settings import router as settings_router
from .routes_setup import router as setup_router
from .routes_system import router as system_router
from .routes_tools import router as tools_router
from .routes_tasks import router as tasks_router
from .revalidate import require_revalidation

__all__ = ["create_app", "start_background_scheduler"]


async def start_background_scheduler(app: FastAPI) -> None:
    """Advance the coordinator on a timer while the console is running.

    The scheduler lock inside the coordinator guarantees that this loop and a
    separate ``tessallite-bot watch`` process never dispatch the same job twice.
    """
    coordinator: Coordinator = app.state.coordinator
    interval = max(coordinator.config.web.background_tick_interval_seconds, 0.5)
    try:
        while True:
            await asyncio.sleep(interval)
            try:
                await asyncio.to_thread(coordinator.tick)
            except Exception:  # pragma: no cover - the loop must never die
                pass
            # enabled scenarios advance here only, in the one web server process
            try:
                await asyncio.to_thread(app.state.loop.tick)
            except Exception:  # pragma: no cover - the loop must never die, but must say why
                logging.getLogger("tessallite_bot.loop").exception("scenario loop pass failed")
            # recorded events become conversation chips without anyone polling
            try:
                await asyncio.to_thread(narrator.narrate, coordinator)
            except Exception:  # pragma: no cover - narration must never stop the loop
                logging.getLogger("tessallite_bot.loop").exception("narration pass failed")
    except asyncio.CancelledError:  # pragma: no cover - shutdown path
        raise


def create_app(config: Config, coordinator: Coordinator | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    if coordinator is None:
        coordinator = Coordinator(config)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        task = None
        if application.state.config.web.background_tick:
            task = asyncio.create_task(start_background_scheduler(application))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="tessallite-bot Workplan Orchestrator",
        description="Corporate Workplan Orchestration & Multi-Machine Agent Dispatch API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.coordinator = coordinator
    app.state.loop = LoopDriver(coordinator)
    app.state.chief_in_background = True  # tests answer inline

    # CORS middleware
    origins = list(config.web.cors_origins) if config.web.cors_origins else ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    require_revalidation(app)

    # Authentication middleware
    @app.middleware("http")
    async def auth_middleware(request: Request, call_next: Callable) -> Response:
        expected_token = request.app.state.config.web.token
        if expected_token and request.url.path.startswith("/api/"):
            # Check Authorization header, X-API-Token, or ?token= query parameter
            auth_header = request.headers.get("Authorization", "")
            token = None
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
            elif "X-API-Token" in request.headers:
                token = request.headers["X-API-Token"].strip()
            elif "token" in request.query_params:
                token = request.query_params["token"].strip()

            if token != expected_token:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing authentication token"},
                )

        return await call_next(request)

    # Register API routers
    app.include_router(system_router)
    app.include_router(conversation_router)
    app.include_router(plans_router)
    app.include_router(settings_router)
    app.include_router(saved_router)
    app.include_router(chat_router)
    app.include_router(operations_router)
    app.include_router(bots_router)
    app.include_router(setup_router)
    app.include_router(scenarios_router)
    app.include_router(tools_router)
    app.include_router(tasks_router)

    # Static assets mount
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(str(static_dir / "index.html"))

        @app.get("/settings")
        async def settings_page() -> FileResponse:
            return FileResponse(str(static_dir / "settings.html"))

        @app.get("/setup")
        async def setup_page() -> FileResponse:
            return FileResponse(str(static_dir / "setup.html"))

        @app.get("/automation")
        async def automation_page() -> FileResponse:
            return FileResponse(str(static_dir / "automation.html"))

    return app
