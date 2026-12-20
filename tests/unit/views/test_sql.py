import logging
from collections.abc import Callable, Iterator
from datetime import date, datetime
from typing import NoReturn, cast

import pytest
from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.adapters.database import create_engine_from_settings, make_session_factory
from river_levels.config import Settings
from river_levels.domain.exceptions import DomainError
from river_levels.views import ReadModelUnavailableError, SqlStationReadModel
from tests.helpers import SENSITIVE


class _FailingFactory(sessionmaker[Session]):
    """A session factory that fails the test if anything opens a session."""

    def __call__(self, **local_kw: object) -> Session:
        pytest.fail("the read model opened a session")


def test_start_after_end_raises_before_opening_a_session() -> None:
    read_model = SqlStationReadModel(_FailingFactory())

    with pytest.raises(ValueError, match="start must not be after end"):
        read_model.daily_max_readings("T1001", None, date(2026, 12, 2), date(2026, 12, 1))


def test_a_datetime_raises_before_opening_a_session() -> None:
    read_model = SqlStationReadModel(_FailingFactory())

    with pytest.raises(ValueError, match="start must be a date, not a datetime"):
        read_model.daily_max_readings("T1001", None, datetime(2026, 12, 1, 23), date(2026, 12, 2))


# A read model over an engine whose URL points at a local port with nothing listening.


@pytest.fixture
def unreachable_read_model(settings: Settings) -> Iterator[SqlStationReadModel]:
    engine = create_engine_from_settings(settings)
    yield SqlStationReadModel(make_session_factory(engine))
    engine.dispose()


_CALLS: dict[str, Callable[[SqlStationReadModel], object]] = {
    "list_stations": lambda read_model: read_model.list_stations(),
    "list_searchable_stations": lambda read_model: read_model.list_searchable_stations(),
    "get_station": lambda read_model: read_model.get_station("T1001"),
    "daily_max_readings": lambda read_model: read_model.daily_max_readings(
        "T1001", None, date(2026, 12, 1), date(2026, 12, 2)
    ),
}


@pytest.mark.parametrize("method", list(_CALLS))
def test_an_unreachable_database_raises_read_model_unavailable(
    unreachable_read_model: SqlStationReadModel,
    caplog: pytest.LogCaptureFixture,
    method: str,
) -> None:
    caplog.set_level(logging.WARNING, logger="river_levels.views.sql")

    with pytest.raises(ReadModelUnavailableError) as excinfo:
        _CALLS[method](unreachable_read_model)

    assert str(excinfo.value) == "The station data store is unavailable"
    assert isinstance(excinfo.value.__cause__, OperationalError)
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert message.startswith("Station read model unavailable: OperationalError: ")
    assert "\n" not in message
    assert SENSITIVE not in message


def test_the_unavailable_error_never_carries_connection_details() -> None:
    error = ReadModelUnavailableError()

    assert str(error) == "The station data store is unavailable"
    assert not isinstance(error, DomainError)


class _BrokenSession:
    """A session whose every statement fails with the given error."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def __enter__(self) -> "_BrokenSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, *args: object, **kwargs: object) -> NoReturn:
        raise self._error


class _BrokenFactory(sessionmaker[Session]):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    def __call__(self, **local_kw: object) -> Session:
        return cast(Session, _BrokenSession(self._error))


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(
            InterfaceError("SELECT 1", {}, Exception("connection already closed")),
            id="closed-connection",
        ),
        pytest.param(
            PoolTimeoutError("QueuePool limit of size 5 overflow 10 reached"),
            id="pool-exhausted",
        ),
    ],
)
def test_a_closed_connection_or_a_full_pool_is_unavailable_too(error: Exception) -> None:
    read_model = SqlStationReadModel(_BrokenFactory(error))

    with pytest.raises(ReadModelUnavailableError) as excinfo:
        read_model.list_stations()

    assert excinfo.value.__cause__ is error


def test_other_database_errors_are_not_translated() -> None:
    error = ProgrammingError("SELECT", {}, Exception('relation "station" does not exist'))
    read_model = SqlStationReadModel(_BrokenFactory(error))

    with pytest.raises(ProgrammingError):
        read_model.list_stations()


class _ScriptedSession(_BrokenSession):
    """Fails with the given error, or returns no rows when the error is ``None``."""

    def __init__(self, error: Exception | None) -> None:
        self._outcome = error

    def execute(self, *args: object, **kwargs: object) -> list[object]:  # type: ignore[override]
        if self._outcome is not None:
            raise self._outcome
        return []


class _ScriptedFactory(sessionmaker[Session]):
    """Each session it opens takes the next outcome from the script."""

    def __init__(self, *outcomes: Exception | None) -> None:
        super().__init__()
        self._outcomes = list(outcomes)

    def __call__(self, **local_kw: object) -> Session:
        return cast(Session, _ScriptedSession(self._outcomes.pop(0)))


def test_an_outage_warns_once_and_logs_the_recovery(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="river_levels.views.sql")
    refused = OperationalError("SELECT 1", {}, Exception("connection refused"))
    read_model = SqlStationReadModel(_ScriptedFactory(refused, refused, refused, None, refused))

    for _ in range(3):
        with pytest.raises(ReadModelUnavailableError):
            read_model.list_stations()
    assert read_model.list_stations() == []
    with pytest.raises(ReadModelUnavailableError):
        read_model.list_stations()

    levels = [(record.levelname, record.getMessage().split(":")[0]) for record in caplog.records]
    assert levels == [
        ("WARNING", "Station read model unavailable"),
        ("DEBUG", "Station read model unavailable"),
        ("DEBUG", "Station read model unavailable"),
        ("INFO", "Station read model available again"),
        ("WARNING", "Station read model unavailable"),
    ]
