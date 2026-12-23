from pathlib import Path

import pytest
from pydantic import ValidationError

from river_levels.config import DEFAULT_DATABASE_URL, Settings, get_settings
from tests.helpers import SENSITIVE

ENV_VARS = (
    "RIVER_LEVELS_ENVIRONMENT",
    "RIVER_LEVELS_LOG_LEVEL",
    "RIVER_LEVELS_BUILD_VERSION",
    "RIVER_LEVELS_CORS_ORIGINS",
    "RIVER_LEVELS_DATABASE_URL",
    "RIVER_LEVELS_DATABASE_CONNECT_TIMEOUT_SECONDS",
    "RIVER_LEVELS_CACHE_MAX_AGE_SECONDS",
    "RIVER_LEVELS_DAILY_READINGS_MAX_DAYS",
    "RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    # Run from an empty directory so a developer's local .env is not picked up.
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()


def test_defaults_apply_when_no_environment_is_set() -> None:
    settings = Settings()

    assert settings.environment == "local"
    assert settings.log_level == "INFO"
    assert settings.build_version is None
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.database_url.get_secret_value() == DEFAULT_DATABASE_URL
    assert settings.database_connect_timeout_seconds == 5
    assert settings.cache_max_age_seconds == 300
    assert settings.daily_readings_max_days == 1827
    assert settings.search_index_ttl_seconds == 300


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("RIVER_LEVELS_CORS_ORIGINS", '["https://a.example", "https://b.example"]')

    settings = Settings()

    assert settings.log_level == "DEBUG"
    assert settings.cors_origins == ["https://a.example", "https://b.example"]


def test_invalid_value_fails_naming_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError, match="log_level"):
        Settings()


def test_build_version_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_BUILD_VERSION", "1.4.0-42")

    assert Settings().build_version == "1.4.0-42"


def test_empty_build_version_counts_as_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_BUILD_VERSION", "")

    assert Settings().build_version is None


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_default_database_url_has_no_credentials() -> None:
    assert "@" not in DEFAULT_DATABASE_URL
    assert DEFAULT_DATABASE_URL == "postgresql+psycopg://localhost:5432/river_levels"


def test_psycopg_database_url_is_kept_as_given(monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"postgresql+psycopg://app:{SENSITIVE}@db.example:5433/river_levels"
    monkeypatch.setenv("RIVER_LEVELS_DATABASE_URL", url)

    assert Settings().database_url.get_secret_value() == url


@pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
def test_plain_postgres_url_is_switched_to_psycopg(
    monkeypatch: pytest.MonkeyPatch, scheme: str
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DATABASE_URL", f"{scheme}://app:{SENSITIVE}@db.example/rl")

    url = Settings().database_url.get_secret_value()

    assert url == f"postgresql+psycopg://app:{SENSITIVE}@db.example/rl"


@pytest.mark.parametrize(
    "url",
    [
        f"mysql://app:{SENSITIVE}@db.example/rl",
        f"postgresql+asyncpg://app:{SENSITIVE}@db.example/rl",
        f"sqlite:///{SENSITIVE}.db",
        f"not a url {SENSITIVE}",
        f"postgresql://app:{SENSITIVE}@db.example:notaport/rl",
    ],
)
def test_non_postgres_database_url_fails_without_showing_the_value(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DATABASE_URL", url)

    with pytest.raises(ValidationError, match="database_url") as excinfo:
        Settings()

    assert "postgresql+psycopg://" in str(excinfo.value)
    assert SENSITIVE not in str(excinfo.value)


def test_database_password_is_hidden_when_settings_are_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DATABASE_URL", f"postgresql://app:{SENSITIVE}@db.example/rl")

    settings = Settings()

    assert SENSITIVE not in repr(settings)
    assert SENSITIVE not in str(settings)
    assert SENSITIVE not in settings.model_dump_json()


@pytest.mark.parametrize("timeout", ["0", "-1"])
def test_connect_timeout_must_be_positive(monkeypatch: pytest.MonkeyPatch, timeout: str) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DATABASE_CONNECT_TIMEOUT_SECONDS", timeout)

    with pytest.raises(ValidationError, match="database_connect_timeout_seconds"):
        Settings()


@pytest.mark.parametrize("seconds", ["0", "60"])
def test_cache_max_age_can_be_set(monkeypatch: pytest.MonkeyPatch, seconds: str) -> None:
    monkeypatch.setenv("RIVER_LEVELS_CACHE_MAX_AGE_SECONDS", seconds)

    assert Settings().cache_max_age_seconds == int(seconds)


def test_cache_max_age_must_not_be_negative(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_CACHE_MAX_AGE_SECONDS", "-1")

    with pytest.raises(ValidationError, match="cache_max_age_seconds"):
        Settings()


@pytest.mark.parametrize("days", ["365", "3653"])
def test_daily_readings_max_days_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, days: str
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DAILY_READINGS_MAX_DAYS", days)

    assert Settings().daily_readings_max_days == int(days)


@pytest.mark.parametrize("days", ["364", "0", "-1"])
def test_daily_readings_max_days_must_fit_the_default_range(
    monkeypatch: pytest.MonkeyPatch, days: str
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_DAILY_READINGS_MAX_DAYS", days)

    with pytest.raises(ValidationError, match="daily_readings_max_days"):
        Settings()


@pytest.mark.parametrize("seconds", ["0", "60", "3600"])
def test_search_index_ttl_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, seconds: str
) -> None:
    monkeypatch.setenv("RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS", seconds)

    assert Settings().search_index_ttl_seconds == int(seconds)


def test_search_index_ttl_must_not_be_negative(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS", "-1")

    with pytest.raises(ValidationError, match="search_index_ttl_seconds"):
        Settings()
