import re
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from river_levels.config import Settings
from river_levels.entrypoints.api.date_range import (
    DEFAULT_RANGE_DAYS,
    LATEST_END,
    DateRange,
    DateRangeError,
    resolve_date_range,
    seconds_until_next_utc_day,
)

TODAY = date(2026, 12, 18)
MAX_DAYS = 1827
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _resolve(start: date | None, end: date | None, *, max_days: int = MAX_DAYS) -> DateRange:
    return resolve_date_range(start, end, today=TODAY, max_days=max_days)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        pytest.param(None, None, DateRange(date(2025, 12, 19), TODAY), id="neither"),
        pytest.param(
            date(2026, 1, 1), None, DateRange(date(2026, 1, 1), date(2026, 12, 31)), id="start"
        ),
        pytest.param(
            None, date(2026, 12, 31), DateRange(date(2026, 1, 1), date(2026, 12, 31)), id="end"
        ),
        pytest.param(
            date(2026, 12, 1),
            date(2026, 12, 2),
            DateRange(date(2026, 12, 1), date(2026, 12, 2)),
            id="both",
        ),
        pytest.param(
            date(2026, 12, 1),
            date(2026, 12, 1),
            DateRange(date(2026, 12, 1), date(2026, 12, 1)),
            id="one-day",
        ),
        # 2024 is a leap year, so 364 days on from 29 February is 27 February.
        pytest.param(
            date(2024, 2, 29), None, DateRange(date(2024, 2, 29), date(2025, 2, 27)), id="leap"
        ),
        pytest.param(
            None,
            date(2024, 12, 31),
            DateRange(date(2024, 1, 2), date(2024, 12, 31)),
            id="leap-end",
        ),
        pytest.param(
            date(2027, 1, 1),
            date(2027, 6, 30),
            DateRange(date(2027, 1, 1), date(2027, 6, 30)),
            id="future",
        ),
        pytest.param(date.min, None, DateRange(date.min, date(1, 12, 31)), id="earliest"),
        pytest.param(
            None, LATEST_END, DateRange(LATEST_END - timedelta(days=364), LATEST_END), id="latest"
        ),
        pytest.param(
            LATEST_END - timedelta(days=364),
            None,
            DateRange(LATEST_END - timedelta(days=364), LATEST_END),
            id="latest-default-end",
        ),
    ],
)
def test_the_range_is_resolved(start: date | None, end: date | None, expected: DateRange) -> None:
    assert _resolve(start, end) == expected


@pytest.mark.parametrize(
    ("start", "end"), [(None, None), (date(2026, 1, 1), None), (None, date(2026, 6, 30))]
)
def test_a_default_range_is_365_days_counting_both_ends(
    start: date | None, end: date | None
) -> None:
    assert _resolve(start, end).days == DEFAULT_RANGE_DAYS == 365


def test_days_counts_both_ends() -> None:
    assert DateRange(date(2026, 12, 1), date(2026, 12, 1)).days == 1
    assert DateRange(date(2026, 12, 1), date(2026, 12, 31)).days == 31


def test_a_range_of_exactly_max_days_is_accepted() -> None:
    start = date(2020, 1, 1)
    end = start + timedelta(days=MAX_DAYS - 1)

    assert _resolve(start, end).days == MAX_DAYS


def test_the_limit_is_the_one_given() -> None:
    assert _resolve(date(2026, 1, 1), date(2026, 12, 31), max_days=365).days == 365
    with pytest.raises(DateRangeError, match="at most 365 days"):
        _resolve(date(2026, 1, 1), date(2027, 1, 1), max_days=365)


@pytest.mark.parametrize(
    ("start", "end", "error_type", "parameter", "message"),
    [
        pytest.param(
            date(2020, 1, 1),
            date(2020, 1, 1) + timedelta(days=MAX_DAYS),
            "date_range_too_long",
            None,
            "The range from start to end must be at most 1827 days",
            id="one-day-over",
        ),
        pytest.param(
            date(2026, 12, 2),
            date(2026, 12, 1),
            "date_range_order",
            None,
            "start must be on or before end",
            id="start-after-end",
        ),
        pytest.param(
            date(9999, 6, 1),
            None,
            "date_out_of_range",
            "start",
            "start is too late to work out a default end; give end as well",
            id="default-end-overflows",
        ),
        # start + 364 days is exactly date.max: no overflow, but past LATEST_END. The client
        # sent no end, so start is blamed, not end.
        pytest.param(
            date(9999, 1, 1),
            None,
            "date_out_of_range",
            "start",
            "start is too late to work out a default end; give end as well",
            id="default-end-is-date-max",
        ),
        pytest.param(
            None,
            date(1, 6, 1),
            "date_out_of_range",
            "end",
            "end is too early to work out a default start; give start as well",
            id="default-start-overflows",
        ),
        pytest.param(
            date(9999, 12, 1),
            date.max,
            "date_out_of_range",
            "end",
            "end must be on or before 9999-12-30",
            id="end-is-date-max",
        ),
        pytest.param(
            None,
            date.max,
            "date_out_of_range",
            "end",
            "end must be on or before 9999-12-30",
            id="only-end-is-date-max",
        ),
    ],
)
def test_a_bad_range_is_an_error(
    start: date | None,
    end: date | None,
    error_type: str,
    parameter: str | None,
    message: str,
) -> None:
    with pytest.raises(DateRangeError) as excinfo:
        _resolve(start, end)

    error = excinfo.value
    assert str(error) == message
    assert error.error_type == error_type
    assert error.parameter == parameter
    # The message never repeats a date the client sent (the fixed 9999-12-30 is not input).
    for given in (start, end):
        if given is not None:
            assert given.isoformat() not in str(error)
    assert _ISO_DATE.findall(str(error)) in ([], [LATEST_END.isoformat()])


def test_a_range_error_is_a_value_error() -> None:
    assert issubclass(DateRangeError, ValueError)


def test_the_latest_end_is_the_day_before_date_max() -> None:
    assert date(9999, 12, 30) == LATEST_END


def test_the_default_range_fits_the_lowest_allowed_limit() -> None:
    floor = Settings.model_fields["daily_readings_max_days"].metadata[0].ge

    assert floor == DEFAULT_RANGE_DAYS
    assert _resolve(None, None, max_days=floor).days == DEFAULT_RANGE_DAYS


@pytest.mark.parametrize(
    ("now", "seconds"),
    [
        pytest.param(datetime(2026, 12, 18, 0, 0, tzinfo=UTC), 86400, id="midnight"),
        pytest.param(datetime(2026, 12, 18, 12, 0, tzinfo=UTC), 43200, id="midday"),
        pytest.param(datetime(2026, 12, 18, 23, 59, 59, 500000, tzinfo=UTC), 0, id="last-second"),
        # 19:00 in New York (UTC-5) is midnight UTC.
        pytest.param(
            datetime(2026, 12, 18, 18, 0, tzinfo=timezone(timedelta(hours=-5))), 3600, id="offset"
        ),
    ],
)
def test_seconds_until_the_next_utc_day(now: datetime, seconds: int) -> None:
    assert seconds_until_next_utc_day(now) == seconds
