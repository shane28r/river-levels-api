"""FastAPI dependencies shared by the routes."""

from typing import Annotated

from fastapi import Depends, Request

from river_levels.config import Settings
from river_levels.views import StationReadModel


def get_station_read_model(request: Request) -> StationReadModel:
    """The app's read model, built in the lifespan. Tests override this with the fake."""
    read_model: StationReadModel = request.app.state.station_read_model
    return read_model


def get_app_settings(request: Request) -> Settings:
    """The settings the app was built with."""
    settings: Settings = request.app.state.settings
    return settings


StationReadModelDep = Annotated[StationReadModel, Depends(get_station_read_model)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
