"""The date rules for daily readings: defaults and limits, in plain Python.

No FastAPI, Pydantic or settings here: the caller passes in today and the limit, so every rule
can be tested on its own. Dates are whole UTC days and a range counts both ends.
See ``docs/adr/0005-daily-readings-dates.md``.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

DEFAULT_RANGE_DAYS = 365
"""Length of the range when a date is left out, counting both ends."""

LATEST_END = date.max - timedelta(days=1)
"""The latest ``end`` accepted. The read model queries up to the start of the day after
``end``, which doesn't exist for 9999-12-31."""

_DEFAULT_SPAN = timedelta(days=DEFAULT_RANGE_DAYS - 1)


@dataclass(frozen=True, slots=True)
class DateRange:
    """An inclusive range of UTC days."""

    start: date
    end: date

    @property
    def days(self) -> int:
        """How many days the range covers, counting both ends."""
        return (self.end - self.start).days + 1


class DateRangeError(ValueError):
    """A date range the endpoint can't serve.

    ``error_type`` is the machine-readable kind of error. ``parameter`` is the query parameter
    to blame, or ``None`` when the problem is the combination. The message never contains a
    date the client sent.
    """

    def __init__(self, message: str, error_type: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.parameter = parameter


def resolve_date_range(
    start: date | None, end: date | None, *, today: date, max_days: int
) -> DateRange:
    """Fill in a missing ``start`` or ``end``, then check the range.

    With neither date, the range is the last ``DEFAULT_RANGE_DAYS`` days up to ``today``. With
    one, the other is ``DEFAULT_RANGE_DAYS`` days away, counting both ends. Raises
    ``DateRangeError`` if a default would fall outside the calendar, ``end`` is after
    ``LATEST_END``, ``start`` is after ``end``, or the range is longer than ``max_days``.
    """
    if end is None:
        if start is None:
            end = today
            start = today - _DEFAULT_SPAN
        else:
            end = _default_end(start)
    elif start is None:
        try:
            start = end - _DEFAULT_SPAN
        except OverflowError as error:
            raise DateRangeError(
                "end is too early to work out a default start; give start as well",
                "date_out_of_range",
                "end",
            ) from error

    if end > LATEST_END:  # only a given end gets here: a default end is checked above
        raise DateRangeError(
            f"end must be on or before {LATEST_END.isoformat()}", "date_out_of_range", "end"
        )
    if start > end:
        raise DateRangeError("start must be on or before end", "date_range_order")
    date_range = DateRange(start, end)
    if date_range.days > max_days:
        raise DateRangeError(
            f"The range from start to end must be at most {max_days} days",
            "date_range_too_long",
        )
    return date_range


def _default_end(start: date) -> date:
    """``start`` plus the default span, or a ``DateRangeError`` blaming ``start`` if that end
    would be past ``LATEST_END``: the client didn't send ``end``, so it mustn't be blamed."""
    try:
        end = start + _DEFAULT_SPAN
    except OverflowError:
        pass
    else:
        if end <= LATEST_END:
            return end
    raise DateRangeError(
        "start is too late to work out a default end; give end as well",
        "date_out_of_range",
        "start",
    )


def seconds_until_next_utc_day(now: datetime) -> int:
    """Whole seconds from ``now`` (timezone-aware) to the next midnight UTC, at least 0."""
    utc_now = now.astimezone(UTC)
    midnight = datetime.combine(utc_now.date() + timedelta(days=1), time.min, tzinfo=UTC)
    return max(0, int((midnight - utc_now).total_seconds()))
