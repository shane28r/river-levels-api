"""The fake read model and the PostgreSQL one give the same answers on the seeded cases.

Features 4 and 5, and the station search, test their endpoints against the fake, so it must
behave like the real thing.
"""

from datetime import date

import pytest
from sqlalchemy.orm import Session, sessionmaker

from river_levels.domain.exceptions import MeasureNotFoundError, StationNotFoundError
from river_levels.views import SqlStationReadModel, StationReadModel
from tests.fakes import FakeStationReadModel
from tests.integration.views.seed_data import (
    DAILY_MAXIMA,
    DEC_1,
    DEC_2,
    DEC_3,
    LEVEL_101,
    STATIONS,
)


@pytest.fixture(params=["sql", "fake"])
def read_model(
    request: pytest.FixtureRequest, read_only_session_factory: sessionmaker[Session]
) -> StationReadModel:
    if request.param == "sql":
        return SqlStationReadModel(read_only_session_factory)
    return FakeStationReadModel(stations=STATIONS, readings=DAILY_MAXIMA)


@pytest.fixture
def fake() -> FakeStationReadModel:
    return FakeStationReadModel(stations=STATIONS, readings=DAILY_MAXIMA)


@pytest.fixture
def sql(read_only_session_factory: sessionmaker[Session]) -> SqlStationReadModel:
    return SqlStationReadModel(read_only_session_factory)


def test_the_lists_agree(fake: FakeStationReadModel, sql: SqlStationReadModel) -> None:
    assert list(fake.list_stations()) == list(sql.list_stations())


def test_the_searchable_stations_agree(
    fake: FakeStationReadModel, sql: SqlStationReadModel
) -> None:
    # Includes the duplicate reference (T1004, lowest id), no measures (T1006) and no town or
    # river (T1008).
    assert list(fake.list_searchable_stations()) == list(sql.list_searchable_stations())


@pytest.mark.parametrize("reference", [station.reference for station in STATIONS])
def test_the_details_agree(
    fake: FakeStationReadModel, sql: SqlStationReadModel, reference: str
) -> None:
    assert fake.get_station(reference) == sql.get_station(reference)


@pytest.mark.parametrize(
    ("reference", "measure_id", "start", "end"),
    [
        ("T1001", LEVEL_101, DEC_1, DEC_3),
        ("T1001", None, DEC_1, DEC_1),
        ("T1001", LEVEL_101, DEC_2, DEC_2),
        ("T1001", None, DEC_3, date(2026, 12, 31)),
        ("T1002", None, DEC_1, DEC_3),
        ("T1006", None, DEC_1, DEC_3),
    ],
)
def test_the_daily_maxima_agree(
    fake: FakeStationReadModel,
    sql: SqlStationReadModel,
    reference: str,
    measure_id: str | None,
    start: date,
    end: date,
) -> None:
    assert list(fake.daily_max_readings(reference, measure_id, start, end)) == list(
        sql.daily_max_readings(reference, measure_id, start, end)
    )


def test_unknown_reference(read_model: StationReadModel) -> None:
    with pytest.raises(StationNotFoundError):
        read_model.get_station("T9999")
    with pytest.raises(StationNotFoundError):
        read_model.daily_max_readings("T9999", None, DEC_1, DEC_3)


def test_unknown_measure(read_model: StationReadModel) -> None:
    with pytest.raises(MeasureNotFoundError):
        read_model.daily_max_readings("T1002", LEVEL_101, DEC_1, DEC_3)


def test_start_after_end_comes_before_the_lookup(read_model: StationReadModel) -> None:
    with pytest.raises(ValueError, match="start must not be after end"):
        read_model.daily_max_readings("T9999", "nope", DEC_2, DEC_1)
