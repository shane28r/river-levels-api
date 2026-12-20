"""The read side: station queries that return DTOs, not domain entities (light CQRS).

Reads go through plain SQL, not repositories or a unit of work. The DTOs, the port, the row
mapping and the station search are framework-free; only `sql` uses SQLAlchemy.
"""

from river_levels.views.dtos import (
    MeasureSummary,
    SearchableStation,
    StationDetail,
    StationSummary,
)
from river_levels.views.port import ReadModelUnavailableError, StationReadModel
from river_levels.views.search import (
    MatchedOn,
    SearchHit,
    SearchIndex,
    SearchResult,
    normalise_query,
    query_terms,
)
from river_levels.views.search_cache import CachedSearchIndex
from river_levels.views.sql import SqlStationReadModel

__all__ = [
    "CachedSearchIndex",
    "MatchedOn",
    "MeasureSummary",
    "ReadModelUnavailableError",
    "SearchHit",
    "SearchIndex",
    "SearchResult",
    "SearchableStation",
    "SqlStationReadModel",
    "StationDetail",
    "StationReadModel",
    "StationSummary",
    "normalise_query",
    "query_terms",
]
