"""Operational health endpoints: liveness (``/health``) and readiness (``/health/ready``)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from river_levels.adapters.database import DatabaseCheck
from river_levels.config import Settings
from river_levels.entrypoints.api.schemas import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


def get_database_check(request: Request) -> DatabaseCheck:
    """Return the app's database check, built in the lifespan. Tests override this."""
    check: DatabaseCheck = request.app.state.database_check
    return check


@router.get("/health")
def health(request: Request) -> HealthResponse:
    """Report that the API process is up, with its version and environment.

    Never touches the database, so it answers even when the database is down.
    """
    settings: Settings = request.app.state.settings
    # The app's own version, so this and the OpenAPI document can't differ.
    return HealthResponse(
        status="ok", version=request.app.version, environment=settings.environment
    )


@router.get(
    "/health/ready",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
def ready(
    response: Response,
    check: Annotated[DatabaseCheck, Depends(get_database_check)],
) -> ReadinessResponse:
    """Report whether the API can reach its database: 200 when it can, 503 when it can't.

    The body never carries connection details or driver error text.
    """
    database_ok = check()
    response.status_code = (
        status.HTTP_200_OK if database_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return ReadinessResponse(
        status="ready" if database_ok else "not_ready",
        checks={"database": "ok" if database_ok else "unavailable"},
    )
