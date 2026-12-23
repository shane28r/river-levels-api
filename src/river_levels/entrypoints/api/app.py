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
from river_levels.entrypoints.api.problems import UnhandledErrorMiddleware, install_problem_handlers
from river_levels.entrypoints.api.routes import health, search, stations
from river_levels.views import CachedSearchIndex, SqlStationReadModel

API_PREFIX = "/api/v1"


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
        # here: routes only get the read-only session factory, the readiness check and the
        # read model built on that factory, and the search index cache over that read model.
        engine = create_engine_from_settings(settings)
        try:
            session_factory = make_session_factory(engine)
            app.state.session_factory = session_factory
            app.state.database_check = make_database_check(engine)
            read_model = SqlStationReadModel(session_factory)
            app.state.station_read_model = read_model
            # Loads nothing yet: the first search reads the stations.
            app.state.station_search = CachedSearchIndex(
                read_model, ttl_seconds=settings.search_index_ttl_seconds
            )
            yield
        finally:
            engine.dispose()

    # No trailing-slash redirects: FastAPI's 307 carries an absolute URL that can point at
    # http:// behind a TLS-terminating proxy. "/api/v1/stations/" is a plain 404 problem instead.
    app = FastAPI(
        title="River Levels API",
        version=settings.build_version or __version__,
        lifespan=lifespan,
        redirect_slashes=False,
    )
    app.state.settings = settings
    install_problem_handlers(app)
    # Middleware added later wraps middleware added earlier. CORS goes outside the 500
    # middleware, so even a 500 carries the CORS headers the browser needs to read it.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "HEAD"],
        allow_headers=["*"],
        expose_headers=["ETag"],
    )
    app.include_router(health.router)
    app.include_router(stations.router, prefix=API_PREFIX)
    app.include_router(search.router, prefix=API_PREFIX)
    return app
