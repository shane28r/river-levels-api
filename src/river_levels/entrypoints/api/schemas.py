"""Pydantic response models for the HTTP API, kept separate from the domain model."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness information about the running API process."""

    status: Literal["ok"]
    version: str
    environment: str
