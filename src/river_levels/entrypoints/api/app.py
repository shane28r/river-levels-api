"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from river_levels import __version__
from river_levels.adapters.database import (
    create_engine_from_settings,
    make_database_check,
    make_session_factory,
)
from river_levels.config import Settings, get_settings
from river_levels.entrypoints.api.routes import health


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API application.

    Tests pass their own ``Settings``; in normal running they are read from the environment.
    Run locally with ``uvicorn river_levels.entrypoints.api.app:create_app --factory``.
    """
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One engine per process. Creating it opens no connection, so the app starts
        # (and /health answers) even when the database is down. The engine itself stays
        # here: routes only get the read-only session factory and the readiness check.
        engine = create_engine_from_settings(settings)
        try:
            app.state.session_factory = make_session_factory(engine)
            app.state.database_check = make_database_check(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="River Levels API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    return app
