"""Application settings, loaded from environment variables prefixed with ``RIVER_LEVELS_``."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration for the application.

    Each field can be overridden by an environment variable, for example
    ``RIVER_LEVELS_LOG_LEVEL=DEBUG``. List values are given as JSON, for example
    ``RIVER_LEVELS_CORS_ORIGINS='["https://example.com"]'``.
    """

    model_config = SettingsConfigDict(
        env_prefix="RIVER_LEVELS_",
        env_file=".env",
        extra="ignore",
    )

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once from the environment."""
    return Settings()
