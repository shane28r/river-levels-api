"""Pydantic response models for the HTTP API, kept separate from the domain model."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness information about the running API process."""

    status: Literal["ok"]
    version: str
    environment: str


class ReadinessResponse(BaseModel):
    """Whether the API can serve requests, with the result of each dependency check."""

    status: Literal["ready", "not_ready"]
    checks: dict[str, Literal["ok", "unavailable"]]
