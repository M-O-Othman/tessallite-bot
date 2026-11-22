"""FastAPI application factory for tessallite_bot."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import signal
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
from .. import config_store, scheduler, service_state
from ..loop_driver import LoopDriver
from . import chief_front
from .routes_bots import harness_router, router as bots_router
from .routes_chat import router as chat_router
from .routes_conversation import router as conversation_router
from .routes_operations import router as operations_router
from .routes_plans import router as plans_router
from .routes_roles import router as roles_router
from .routes_saved import router as saved_router
from .routes_scenarios import router as scenarios_router
from .routes_limits import router as limits_router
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
            await asyncio.to_thread(scheduler.run_pass, coordinator, app.state.loop)
            if await asyncio.to_thread(service_state.ready_to_restart, coordinator, app.state.loop):
                # a clean restart: nothing runs any more; the supervisor starts the service again
                # the server ends from inside: a signal would end the process as killed by it, which
                # systemd's Restart=on-failure does not restart
                app.state.exit_status = service_state.RESTART_STATUS
                if app.state.server is not None:
                    app.state.server.should_exit = True
                else:   # pragma: no cover - served by something other than run_web_server
                    os.kill(os.getpid(), signal.SIGTERM)
                return
    except asyncio.CancelledError:  # pragma: no cover - shutdown path
        raise


def create_app(config: Config, coordinator: Coordinator | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    if coordinator is None:
        coordinator = Coordinator(config)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        task = None
        service_state.record_running(application.state.coordinator.config)
        chief_front.forget_replies(application.state.coordinator)   # no reply outlives the process
        problem = config_store.mirror(application.state.coordinator.config)   # the host copy is current
        if problem:
            logging.getLogger(__name__).warning(problem)
        if application.state.coordinator.config.web.background_tick:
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
    app.state.coordinator = coordinator
    app.state.loop = LoopDriver(coordinator)
    app.state.chief_in_background = True  # tests answer inline
    app.state.exit_status = 0              # RESTART_STATUS after a clean restart (service_state)
    app.state.server = None                # the uvicorn server, when run_web_server serves the app

    require_revalidation(app)

    # Authentication middleware
    @app.middleware("http")
    async def auth_middleware(request: Request, call_next: Callable) -> Response:
        expected_token = request.app.state.coordinator.config.web.token  # current after every save
        if expected_token and request.url.path.startswith("/api/"):
            # Check Authorization header, X-API-Token, or ?token= query parameter
            auth_header = request.headers.get("Authorization", "")
            token = None
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
            elif "X-API-Token" in request.headers:
                token = request.headers["X-API-Token"].strip()
            elif "token" in request.query_params and request.url.path.endswith("/logs/stream"):
                # only the log stream may carry it in the URL (EventSource sends no headers)
                token = request.query_params["token"].strip()

            if token is None or not hmac.compare_digest(token.encode(), expected_token.encode()):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing authentication token"},
                )

        return await call_next(request)

    # Cross-origin calls only from origins the owner lists; the pages themselves are same-origin.
    # The token travels in a header, never a cookie, so credentials are never allowed.
    # Added last so it wraps authentication: a preflight carries no token.
    if config.web.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.web.cors_origins),
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # Register API routers
    app.include_router(system_router)
    app.include_router(conversation_router)
    app.include_router(plans_router)
    app.include_router(limits_router)   # before settings: its PUT /{table} would take /limits
    app.include_router(settings_router)
    app.include_router(saved_router)
    app.include_router(chat_router)
    app.include_router(operations_router)
    app.include_router(bots_router)
    app.include_router(harness_router)
    app.include_router(setup_router)
    app.include_router(scenarios_router)
    app.include_router(tools_router)
    app.include_router(tasks_router)
    app.include_router(roles_router)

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
