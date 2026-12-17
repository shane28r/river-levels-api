from pathlib import Path

import pytest
from pydantic import ValidationError

from river_levels.config import Settings, get_settings

ENV_VARS = ("RIVER_LEVELS_ENVIRONMENT", "RIVER_LEVELS_LOG_LEVEL", "RIVER_LEVELS_CORS_ORIGINS")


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
    assert settings.cors_origins == ["http://localhost:5173"]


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


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()
