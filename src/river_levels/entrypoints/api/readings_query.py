"""Query parameters of the daily readings endpoint, validated before any lookup.

``daily_readings_query`` parses ``start``, ``end`` and ``measure``, rejects a repeated or
unknown parameter, applies the defaults and limits in ``date_range``, and returns a
``DailyReadingsQuery``. Anything wrong is a ``422`` through the existing validation handler, so
a bad request never reaches the read model.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any

from fastapi import Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import AfterValidator, BeforeValidator

from river_levels.config import Settings
from river_levels.entrypoints.api.date_range import (
    DEFAULT_RANGE_DAYS,
    LATEST_END,
    DateRangeError,
    resolve_date_range,
)
from river_levels.entrypoints.api.dependencies import SettingsDep, TodayDep

MAX_MEASURE_ID_LENGTH = 255
QUERY_PARAMETERS = ("start", "end", "measure")

_DEFAULT_MAX_DAYS: int = Settings.model_fields["daily_readings_max_days"].default

# [0-9], not \d: \d also matches other scripts' digits, such as full-width ones.
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _require_iso_date_text(value: object) -> object:
    """Accept only ``YYYY-MM-DD`` text, before Pydantic's lax ``date`` parsing sees it.

    Pydantic alone would also accept a datetime such as ``2026-12-01T00:00:00`` and a Unix
    timestamp such as ``1733011200``.
    """
    if isinstance(value, str) and _ISO_DATE.fullmatch(value) is None:
        raise ValueError("must be a date in YYYY-MM-DD format")
    return value


def _require_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value  # unchanged: the id is matched exactly, as given


IsoDate = Annotated[date, BeforeValidator(_require_iso_date_text)]
MeasureId = Annotated[str, AfterValidator(_require_non_blank)]

_LIMIT_TEXT = (
    "A range may cover at most `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS` days, counting both ends "
    f"({_DEFAULT_MAX_DAYS} unless configured)."
)
_START_DESCRIPTION = (
    "First UTC day, `YYYY-MM-DD`, inclusive. "
    f"Defaults to {DEFAULT_RANGE_DAYS - 1} days before `end`, so the range is "
    f"{DEFAULT_RANGE_DAYS} days. {_LIMIT_TEXT}"
)
_END_DESCRIPTION = (
    "Last UTC day, `YYYY-MM-DD`, inclusive, at most "
    f"{LATEST_END.isoformat()}. Defaults to today (UTC) when `start` is also left out, "
    f"otherwise to {DEFAULT_RANGE_DAYS - 1} days after `start`. {_LIMIT_TEXT}"
)
_MEASURE_DESCRIPTION = (
    "One measure id of the station, matched exactly. Leave out for every measure. "
    f"At most {MAX_MEASURE_ID_LENGTH} characters."
)


@dataclass(frozen=True, slots=True)
class DailyReadingsQuery:
    """A validated request: an inclusive range of UTC days, and optionally one measure.

    ``relative_to_today`` is true when neither date was given, so the range (and the response)
    changes at midnight UTC.
    """

    start: date
    end: date
    measure_id: str | None
    relative_to_today: bool = False


def daily_readings_query(
    request: Request,
    settings: SettingsDep,
    today: TodayDep,
    start: Annotated[IsoDate | None, Query(description=_START_DESCRIPTION)] = None,
    end: Annotated[IsoDate | None, Query(description=_END_DESCRIPTION)] = None,
    measure: Annotated[
        MeasureId | None,
        Query(max_length=MAX_MEASURE_ID_LENGTH, description=_MEASURE_DESCRIPTION),
    ] = None,
) -> DailyReadingsQuery:
    """Apply the defaults and limits. A range error becomes the same ``422`` as a bad value.

    A repeated parameter is rejected rather than letting the last copy win, so a bad date can't
    be silently ignored; an unknown one is rejected so a misspelt ``start`` isn't silently the
    default range.
    """
    name_errors = _parameter_name_errors(request.query_params.multi_items())
    if name_errors:
        raise RequestValidationError(name_errors)
    try:
        date_range = resolve_date_range(
            start, end, today=today, max_days=settings.daily_readings_max_days
        )
    except DateRangeError as error:
        loc = ("query", error.parameter) if error.parameter else ("query",)
        raise RequestValidationError(
            [{"loc": loc, "msg": str(error), "type": error.error_type}]
        ) from error
    return DailyReadingsQuery(
        date_range.start,
        date_range.end,
        measure,
        relative_to_today=start is None and end is None,
    )


def _parameter_name_errors(items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """One error per repeated known parameter and per unknown parameter, in request order.

    The ``loc`` names the parameter, as for any query error; no value is ever repeated.
    """
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    reported: set[str] = set()
    for name, _ in items:
        if name in reported:
            continue
        if name not in QUERY_PARAMETERS:
            errors.append(
                {
                    "loc": ("query", name),
                    "msg": "Unknown query parameter; expected start, end or measure",
                    "type": "extra_forbidden",
                }
            )
            reported.add(name)
        elif name in seen:
            errors.append(
                {
                    "loc": ("query", name),
                    "msg": "must be given at most once",
                    "type": "multiple_values",
                }
            )
            reported.add(name)
        seen.add(name)
    return errors


DailyReadingsQueryDep = Annotated[DailyReadingsQuery, Depends(daily_readings_query)]
