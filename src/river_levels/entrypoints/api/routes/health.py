"""Operational health endpoint."""

from fastapi import APIRouter, Request

from river_levels import __version__
from river_levels.config import Settings
from river_levels.entrypoints.api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health")
def health(request: Request) -> HealthResponse:
    """Report that the API process is up, with its version and environment."""
    settings: Settings = request.app.state.settings
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)
