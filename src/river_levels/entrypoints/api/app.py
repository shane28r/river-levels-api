"""FastAPI application factory."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from river_levels import __version__
from river_levels.config import Settings, get_settings
from river_levels.entrypoints.api.routes import health


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API application.

    Tests pass their own ``Settings``; in normal running they are read from the environment.
    Run locally with ``uvicorn river_levels.entrypoints.api.app:create_app --factory``.
    """
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)

    app = FastAPI(title="River Levels API", version=__version__)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    return app
