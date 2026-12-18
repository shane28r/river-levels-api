"""Station endpoints: the list, one station in full, and a station's daily maxima.

Routes are thin: read model calls, an explicit mapping onto the schema, and the response.
Errors are left to the handlers in ``problems.py``. They are plain ``def`` functions, so FastAPI
runs the blocking read model in its thread pool.

Each route also answers ``HEAD`` (RFC 9110 requires it alongside ``GET``): the same status and
headers, and the server leaves the body out. ``HEAD`` is kept out of the OpenAPI document
(see ``problems._document_problems``).
"""

from fastapi import APIRouter, Request, Response

from river_levels.entrypoints.api.caching import CACHED_RESPONSES, cached_json_response
from river_levels.entrypoints.api.date_range import seconds_until_next_utc_day
from river_levels.entrypoints.api.dependencies import NowDep, SettingsDep, StationReadModelDep
from river_levels.entrypoints.api.problems import COMMON_PROBLEM_RESPONSES, problem_response_doc
from river_levels.entrypoints.api.readings_query import DailyReadingsQueryDep
from river_levels.entrypoints.api.schemas import (
    DailyReadingsResponse,
    StationListResponse,
    StationResponse,
)

# HEAD answers like GET without the body. The OpenAPI document only lists GET.
READ_METHODS = ["GET", "HEAD"]

router = APIRouter(prefix="/stations", tags=["stations"], responses=COMMON_PROBLEM_RESPONSES)


@router.api_route(
    "", methods=READ_METHODS, response_model=StationListResponse, responses=CACHED_RESPONSES
)
def list_stations(
    request: Request, read_model: StationReadModelDep, settings: SettingsDep
) -> Response:
    """Every station, ordered by reference, with its location and a short list of its measures."""
    body = StationListResponse.from_dtos(read_model.list_stations())
    return cached_json_response(request, body, settings.cache_max_age_seconds)


@router.api_route(
    "/{reference}",
    methods=READ_METHODS,
    response_model=StationResponse,
    responses={**CACHED_RESPONSES, 404: problem_response_doc("No station has this reference")},
)
def get_station(
    reference: str, request: Request, read_model: StationReadModelDep, settings: SettingsDep
) -> Response:
    """One station in full: details, typical range and every measure.

    The reference is matched exactly as given, including case.
    """
    body = StationResponse.from_dto(read_model.get_station(reference))
    return cached_json_response(request, body, settings.cache_max_age_seconds)


@router.api_route(
    "/{reference}/readings/daily",
    methods=READ_METHODS,
    response_model=DailyReadingsResponse,
    responses={
        **CACHED_RESPONSES,
        404: problem_response_doc("No station has this reference, or it has no such measure"),
    },
)
def get_daily_readings(
    reference: str,
    query: DailyReadingsQueryDep,
    request: Request,
    read_model: StationReadModelDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    """The highest value of each measure on each UTC day from `start` to `end`, inclusive.

    Dates are `YYYY-MM-DD` UTC days. With no dates, the range is the last 365 days up to today
    (UTC); with one, the other is 364 days away. A range may cover at most
    `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS` days. The response echoes the dates used. Every
    measure of the station is listed, in the station's order, with an empty list when it has
    no readings; `measure` narrows it to one. Days with no readings are left out. A repeated
    or unknown query parameter is a `422`.
    """
    station = read_model.get_station(reference)
    readings = read_model.daily_max_readings(reference, query.measure_id, query.start, query.end)
    body = DailyReadingsResponse.from_results(
        station, readings, start=query.start, end=query.end, measure_id=query.measure_id
    )
    max_age = settings.cache_max_age_seconds
    if query.relative_to_today:
        # The default range moves at midnight UTC: don't let a cache keep yesterday's.
        max_age = min(max_age, seconds_until_next_utc_day(now))
    return cached_json_response(request, body, max_age)
