import dataclasses
import math
from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import DailyReading

LEVEL_ID = "E24805-level-stage-i-15_min-mAOD"


def test_holds_day_measure_and_maximum() -> None:
    reading = DailyReading(day=date(2024, 1, 1), measure_id=LEVEL_ID, max_value=1.5)

    assert reading.day == date(2024, 1, 1)
    assert reading.measure_id == LEVEL_ID
    assert reading.max_value == 1.5


def test_is_immutable() -> None:
    reading = DailyReading(day=date(2024, 1, 1), measure_id=LEVEL_ID, max_value=1.5)

    with pytest.raises(dataclasses.FrozenInstanceError):
        reading.max_value = 2.0  # type: ignore[misc]


@pytest.mark.parametrize("moment", [datetime(2024, 1, 1), datetime(2024, 1, 1, 12, 30, tzinfo=UTC)])
def test_rejects_a_datetime_as_the_day(moment: datetime) -> None:
    with pytest.raises(InvalidDomainValueError, match="must be a date, not a datetime"):
        DailyReading(day=moment, measure_id=LEVEL_ID, max_value=1.5)


@pytest.mark.parametrize("blank", ["", "  "])
def test_rejects_blank_measure_id(blank: str) -> None:
    with pytest.raises(InvalidDomainValueError, match="measure_id must not be blank"):
        DailyReading(day=date(2024, 1, 1), measure_id=blank, max_value=1.5)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_max_value(bad: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="max_value must be a finite number"):
        DailyReading(day=date(2024, 1, 1), measure_id=LEVEL_ID, max_value=bad)


def test_accepts_zero_and_negative_maximums() -> None:
    assert DailyReading(day=date(2024, 1, 1), measure_id=LEVEL_ID, max_value=-0.4).max_value < 0


def test_sorts_by_day_then_measure_id() -> None:
    a = DailyReading(day=date(2024, 1, 1), measure_id="b", max_value=9.0)
    b = DailyReading(day=date(2024, 1, 1), measure_id="a", max_value=1.0)
    c = DailyReading(day=date(2023, 12, 31), measure_id="z", max_value=5.0)

    assert sorted([a, b, c]) == [c, b, a]


# Properties

daily_readings = st.builds(
    DailyReading,
    day=st.dates(),
    measure_id=st.sampled_from(["level", "flow", "level-downstream"]),
    max_value=st.floats(min_value=-10.0, max_value=10.0),
)


@given(st.lists(daily_readings, max_size=30).flatmap(st.permutations))
def test_sorting_a_shuffled_list_orders_by_day_then_measure(
    readings: list[DailyReading],
) -> None:
    ordered = sorted(readings)

    keys = [(reading.day, reading.measure_id) for reading in ordered]
    assert keys == sorted(keys)
