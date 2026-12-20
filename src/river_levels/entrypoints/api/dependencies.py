"""FastAPI dependencies shared by the routes."""

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import Depends, Request

from river_levels.config import Settings
from river_levels.views import CachedSearchIndex, StationReadModel


def get_station_read_model(request: Request) -> StationReadModel:
    """The app's read model, built in the lifespan. Tests override this with the fake."""
    read_model: StationReadModel = request.app.state.station_read_model
    return read_model


def get_station_search(request: Request) -> CachedSearchIndex:
    """The app's search index cache, built in the lifespan. Tests override this."""
    search: CachedSearchIndex = request.app.state.station_search
    return search


def get_app_settings(request: Request) -> Settings:
    """The settings the app was built with."""
    settings: Settings = request.app.state.settings
    return settings


def get_now() -> datetime:
    """The current time in UTC. Tests override this dependency with a fixed time."""
    return datetime.now(UTC)


NowDep = Annotated[datetime, Depends(get_now)]


def get_today(now: NowDep) -> date:
    """The current UTC date. Tests override this dependency with a fixed date.

    FastAPI resolves it, and ``get_now``, once per request, so a default range can't straddle
    midnight.
    """
    return now.date()


StationReadModelDep = Annotated[StationReadModel, Depends(get_station_read_model)]
StationSearchDep = Annotated[CachedSearchIndex, Depends(get_station_search)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
TodayDep = Annotated[date, Depends(get_today)]
