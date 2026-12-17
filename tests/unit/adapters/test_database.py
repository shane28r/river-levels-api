import logging
from typing import Any

import pytest
from sqlalchemy import Engine

from river_levels.adapters import database
from river_levels.adapters.database import (
    check_database,
    create_engine_from_settings,
    make_database_check,
    make_session_factory,
    read_only_engine,
)
from river_levels.config import Settings
from tests.helpers import SENSITIVE


@pytest.fixture
def engine(settings: Settings) -> Engine:
    """An engine for a local port with nothing listening (see the shared settings)."""
    return create_engine_from_settings(settings)


def test_engine_uses_psycopg(engine: Engine) -> None:
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "psycopg"


def test_engine_pre_pings_and_applies_the_connect_timeout(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_create_engine(url: str, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(database, "create_engine", fake_create_engine)

    create_engine_from_settings(settings)

    assert calls == [{"pool_pre_ping": True, "connect_args": {"connect_timeout": 1}}]


def test_read_only_engine_shares_the_pool(engine: Engine) -> None:
    view = read_only_engine(engine)

    assert view.pool is engine.pool
    assert view.get_execution_options()["postgresql_readonly"] is True
    assert "postgresql_readonly" not in engine.get_execution_options()


def test_default_session_factory_is_read_only(engine: Engine) -> None:
    factory = make_session_factory(engine)

    with factory() as session:
        bind = session.get_bind()
        assert bind.get_execution_options().get("postgresql_readonly") is True


def test_writable_session_factory_is_not_read_only(engine: Engine) -> None:
    factory = make_session_factory(engine, read_only=False)

    with factory() as session:
        bind = session.get_bind()
        assert "postgresql_readonly" not in bind.get_execution_options()


def test_session_factory_keeps_objects_loaded_after_commit(engine: Engine) -> None:
    assert make_session_factory(engine).kw["expire_on_commit"] is False


def test_check_database_is_false_when_nothing_is_listening(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="river_levels.adapters.database"):
        assert check_database(engine) is False

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert message.startswith("Database check failed: OperationalError: ")
    assert "\n" not in message
    assert "sqlalche.me" not in message
    assert SENSITIVE not in caplog.text


def test_make_database_check_binds_the_engine(engine: Engine) -> None:
    assert make_database_check(engine)() is False
