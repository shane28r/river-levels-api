"""Application settings, loaded from environment variables prefixed with ``RIVER_LEVELS_``."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# SQLAlchemy parses the database URL, so the rules here match what the engine accepts.
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# No user or password here: supply the full URL, with credentials, in .env.
DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/river_levels"

_PSYCOPG_DRIVER = "postgresql+psycopg"
_PLAIN_POSTGRES_DRIVERS = frozenset({"postgresql", "postgres"})
_NOT_POSTGRES = "database_url must be a postgresql:// or postgresql+psycopg:// URL"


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
        # A bad value, which may hold a password, never appears in validation errors.
        hide_input_in_errors=True,
    )

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Set inside the Docker image, such as "1.4.0-42". None means the package version is used.
    build_version: str | None = None
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: SecretStr = SecretStr(DEFAULT_DATABASE_URL)
    database_connect_timeout_seconds: int = Field(default=5, gt=0)
    # How long clients may reuse a read response before asking again (with its ETag).
    cache_max_age_seconds: int = Field(default=300, ge=0)
    # The longest range, in days counting both ends, one daily readings request may ask for.
    # At least 365, so the default range (the last 365 days) always fits.
    daily_readings_max_days: int = Field(default=1827, ge=365)
    # How long a loaded search index is used before the next search reloads it.
    # 0 reloads on every search, which turns the cache off.
    search_index_ttl_seconds: int = Field(default=300, ge=0)

    @field_validator("build_version", mode="after")
    @classmethod
    def _empty_build_version_is_not_set(cls, value: str | None) -> str | None:
        """An image built without a version sets the variable to an empty string."""
        return value or None

    @field_validator("database_url", mode="after")
    @classmethod
    def _use_psycopg_driver(cls, value: SecretStr) -> SecretStr:
        """Accept any PostgreSQL URL, and make sure it uses the psycopg 3 driver.

        The error message never includes the value, because it may hold a password.
        """
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError(_NOT_POSTGRES) from None
        if url.drivername == _PSYCOPG_DRIVER:
            return value
        if url.drivername in _PLAIN_POSTGRES_DRIVERS:
            psycopg_url = url.set(drivername=_PSYCOPG_DRIVER)
            return SecretStr(psycopg_url.render_as_string(hide_password=False))
        raise ValueError(_NOT_POSTGRES)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once from the environment."""
    return Settings()
