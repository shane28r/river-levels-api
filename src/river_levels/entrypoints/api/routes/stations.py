"""Station endpoints: the list and one station in full.

Routes are thin: one read model call, an explicit mapping onto the schema, and the response.
Errors are left to the handlers in ``problems.py``. They are plain ``def`` functions, so FastAPI
runs the blocking read model in its thread pool.

Each route also answers ``HEAD`` (RFC 9110 requires it alongside ``GET``): the same status and
headers, and the server leaves the body out. ``HEAD`` is kept out of the OpenAPI document
(see ``problems._document_problems``).
"""

from fastapi import APIRouter, Request, Response

from river_levels.entrypoints.api.caching import CACHED_RESPONSES, cached_json_response
from river_levels.entrypoints.api.dependencies import SettingsDep, StationReadModelDep
from river_levels.entrypoints.api.problems import COMMON_PROBLEM_RESPONSES, problem_response_doc
from river_levels.entrypoints.api.schemas import StationListResponse, StationResponse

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
