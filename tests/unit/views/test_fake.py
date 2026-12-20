from datetime import date, datetime

import pytest

from river_levels.domain.exceptions import MeasureNotFoundError, StationNotFoundError
from river_levels.domain.model import DailyReading, Measure
from river_levels.views import StationDetail, StationReadModel
from tests.fakes import FakeStationReadModel

LEVEL = Measure(id="A-level", parameter="level")
FLOW = Measure(id="A-flow", parameter="flow")
OTHER = Measure(id="B-level", parameter="level")
STATION_A = StationDetail(reference="A", label="Alpha", measures=(FLOW, LEVEL))
STATION_B = StationDetail(reference="B", label="Bravo", measures=(OTHER,))
DEC_1, DEC_2, DEC_3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


@pytest.fixture
def fake() -> FakeStationReadModel:
    return FakeStationReadModel(
        stations=[STATION_B, STATION_A],
        readings=[
            DailyReading(DEC_2, "A-level", 0.4),
            DailyReading(DEC_1, "A-level", 0.9),
            DailyReading(DEC_1, "A-flow", 12.5),
            DailyReading(DEC_3, "A-level", 0.6),
            DailyReading(DEC_1, "B-level", 1.1),
        ],
    )


def test_is_a_station_read_model(fake: FakeStationReadModel) -> None:
    assert isinstance(fake, StationReadModel)


def test_rejects_two_stations_with_one_reference() -> None:
    with pytest.raises(ValueError, match="'A'"):
        FakeStationReadModel(stations=[STATION_A, STATION_A])


def test_an_empty_fake_lists_nothing() -> None:
    assert FakeStationReadModel().list_stations() == []


def test_lists_summaries_ordered_by_reference(fake: FakeStationReadModel) -> None:
    assert fake.list_stations() == [STATION_A.summary(), STATION_B.summary()]


def test_lists_searchable_stations_ordered_by_reference(fake: FakeStationReadModel) -> None:
    assert fake.list_searchable_stations() == [STATION_A.searchable(), STATION_B.searchable()]


def test_an_empty_fake_has_nothing_to_search() -> None:
    assert FakeStationReadModel().list_searchable_stations() == []


def test_gets_a_station_by_reference(fake: FakeStationReadModel) -> None:
    assert fake.get_station("B") is STATION_B


def test_unknown_reference_raises(fake: FakeStationReadModel) -> None:
    with pytest.raises(StationNotFoundError):
        fake.get_station("a")
    with pytest.raises(StationNotFoundError):
        fake.daily_max_readings("Z", None, DEC_1, DEC_3)


def test_all_measures_in_range_ordered_by_day_then_measure(fake: FakeStationReadModel) -> None:
    assert fake.daily_max_readings("A", None, DEC_1, DEC_2) == [
        DailyReading(DEC_1, "A-flow", 12.5),
        DailyReading(DEC_1, "A-level", 0.9),
        DailyReading(DEC_2, "A-level", 0.4),
    ]


def test_one_measure_with_an_inclusive_range(fake: FakeStationReadModel) -> None:
    assert fake.daily_max_readings("A", "A-level", DEC_2, DEC_2) == [
        DailyReading(DEC_2, "A-level", 0.4)
    ]


def test_no_readings_in_range_is_empty(fake: FakeStationReadModel) -> None:
    assert fake.daily_max_readings("B", None, DEC_2, DEC_3) == []


def test_another_stations_measure_raises(fake: FakeStationReadModel) -> None:
    with pytest.raises(MeasureNotFoundError):
        fake.daily_max_readings("B", "A-level", DEC_1, DEC_3)


def test_start_after_end_raises_first(fake: FakeStationReadModel) -> None:
    with pytest.raises(ValueError, match="start must not be after end"):
        fake.daily_max_readings("Z", "nope", DEC_2, DEC_1)


def test_a_datetime_is_not_a_day(fake: FakeStationReadModel) -> None:
    with pytest.raises(ValueError, match="end must be a date, not a datetime"):
        fake.daily_max_readings("A", None, DEC_1, datetime(2026, 12, 2, 12))


def test_rejects_two_maxima_for_one_measure_on_one_day() -> None:
    with pytest.raises(ValueError, match="'A-level' on 2026-12-01"):
        FakeStationReadModel(
            stations=[STATION_A],
            readings=[DailyReading(DEC_1, "A-level", 0.9), DailyReading(DEC_1, "A-level", 0.5)],
        )
