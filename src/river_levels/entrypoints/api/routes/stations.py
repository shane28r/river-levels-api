"""Station endpoints: the list and one station in full.

Routes are thin: one read model call, an explicit mapping onto the schema, and the response.
Errors are left to the handlers in ``problems.py``. They are plain ``def`` functions, so FastAPI
runs the blocking read model in its thread pool.
"""

from fastapi import APIRouter, Request, Response

from river_levels.entrypoints.api.caching import cached_json_response
from river_levels.entrypoints.api.dependencies import SettingsDep, StationReadModelDep
from river_levels.entrypoints.api.problems import COMMON_PROBLEM_RESPONSES, problem_response_doc
from river_levels.entrypoints.api.schemas import StationListResponse, StationResponse

router = APIRouter(prefix="/stations", tags=["stations"], responses=COMMON_PROBLEM_RESPONSES)


@router.get("", response_model=StationListResponse)
def list_stations(
    request: Request, read_model: StationReadModelDep, settings: SettingsDep
) -> Response:
    """Every station, ordered by reference, with its location and a short list of its measures."""
    body = StationListResponse.from_dtos(read_model.list_stations())
    return cached_json_response(request, body, settings.cache_max_age_seconds)


@router.get(
    "/{reference}",
    response_model=StationResponse,
    responses={404: problem_response_doc("No station has this reference")},
)
def get_station(
    reference: str, request: Request, read_model: StationReadModelDep, settings: SettingsDep
) -> Response:
    """One station in full: details, typical range and every measure.

    The reference is matched exactly as given, including case.
    """
    body = StationResponse.from_dto(read_model.get_station(reference))
    return cached_json_response(request, body, settings.cache_max_age_seconds)
