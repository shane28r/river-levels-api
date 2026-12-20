"""Search endpoints: find stations from a few typed characters, for an autocomplete box.

The route searches the in-memory index that ``CachedSearchIndex`` keeps, so a search doesn't
touch the database while the index is fresh. Query checks happen in ``search_query`` first, so
a bad request never loads the index. Like the station routes, it is a plain ``def`` (FastAPI
runs it in its thread pool) and answers ``HEAD`` as well as ``GET``.
"""

from fastapi import APIRouter, Request, Response

from river_levels.entrypoints.api.caching import CACHED_RESPONSES, cached_json_response
from river_levels.entrypoints.api.dependencies import SettingsDep, StationSearchDep
from river_levels.entrypoints.api.problems import COMMON_PROBLEM_RESPONSES
from river_levels.entrypoints.api.routes import READ_METHODS
from river_levels.entrypoints.api.schemas import StationSearchResponse
from river_levels.entrypoints.api.search_query import SearchQueryDep

router = APIRouter(prefix="/search", tags=["search"], responses=COMMON_PROBLEM_RESPONSES)


@router.api_route(
    "/stations",
    methods=READ_METHODS,
    response_model=StationSearchResponse,
    responses=CACHED_RESPONSES,
)
def search_stations(
    query: SearchQueryDep, request: Request, search: StationSearchDep, settings: SettingsDep
) -> Response:
    """Stations whose label, town or river name has a word starting with each word of `q`, or
    whose reference starts with `q`, best match first.

    Ranking: the reference equals `q`; then the label starts with `q`; then every word of `q`
    starts a word of the label; then of the town or of the river name; then the reference starts
    with `q`; then any other match. Ties are ordered by label ignoring case, then reference.
    `total` counts every match, before `limit`. No match is a `200` with no results.

    The stations are read from the database at most once every
    `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS` (300 unless configured), so a new station can take
    that long to appear.
    """
    result = search.current().search(query.terms, query.limit)
    body = StationSearchResponse.from_result(query, result)
    return cached_json_response(request, body, settings.cache_max_age_seconds)
