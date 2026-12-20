"""The PostgreSQL read model: plain SQL over the Java ingestor's tables.

Two statements: one for stations (the list, the search index and the lookup share it) and one
for daily maxima.
The rules for what each row means live in `river_levels.views.mapping`.
"""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Row, bindparam, text
from sqlalchemy.exc import (
    DBAPIError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.domain.exceptions import MeasureNotFoundError, StationNotFoundError
from river_levels.domain.model import DailyReading
from river_levels.views.dtos import SearchableStation, StationDetail, StationSummary
from river_levels.views.mapping import MappedStation, MeasureRow, StationRow, map_station_rows
from river_levels.views.port import (
    ReadModelUnavailableError,
    StationReadModel,
    check_date_range,
)

logger = logging.getLogger(__name__)

_STATIONS_SELECT = """
SELECT s.id, s.station_reference, s.label, s.town, s.river_name,
       s.ea_area_name, s.ea_region_name, s.lat, s.lon,
       s.typical_range_low, s.typical_range_high,
       t.id AS type_id, t.measure, t.parameter, t.qualifier, t.datum_type,
       t.period, t.unit_name, t.value_type
FROM public.station AS s
LEFT JOIN public.station_reading_type AS t ON t.station_id = s.id
"""
_STATIONS_ORDER = "ORDER BY s.station_reference, s.id, t.measure, t.id"

LIST_STATIONS_SQL = _STATIONS_SELECT + _STATIONS_ORDER
GET_STATION_SQL = _STATIONS_SELECT + "WHERE s.station_reference = :reference\n" + _STATIONS_ORDER

# Both station ids must agree: r.station_id lets PostgreSQL use station_reading_station_id_index,
# and t.station_id makes sure the measure is really this station's.
# The day is grouped by its expression, not the `day` alias: in GROUP BY a bare name means an
# input column first, so a `day` column added to either table would silently change the result.
# Measure ids are ordered with the "C" collation, the code point order Python sorts by, so the
# result doesn't depend on the database's default collation (en_US.utf8 in the Docker image
# ignores punctuation, so "a_x" would sort before "a-y").
DAILY_MAX_SQL = """
SELECT (r.time_stamp AT TIME ZONE 'UTC')::date AS day,
       t.measure                               AS measure_id,
       max(r.station_reading)                  AS max_value
FROM public.station_reading AS r
JOIN public.station_reading_type AS t ON t.id = r.station_reading_type_id
WHERE r.station_id = :station_id
  AND t.station_id = :station_id
  AND t.measure IN :measure_ids
  AND r.time_stamp >= :from_ts
  AND r.time_stamp <  :to_ts
  AND r.station_reading NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8)
GROUP BY (r.time_stamp AT TIME ZONE 'UTC')::date, t.measure
ORDER BY day, t.measure COLLATE "C"
"""

_LIST_STATIONS = text(LIST_STATIONS_SQL)
_GET_STATION = text(GET_STATION_SQL)
_DAILY_MAX = text(DAILY_MAX_SQL).bindparams(bindparam("measure_ids", expanding=True))


class SqlStationReadModel(StationReadModel):
    """Runs the station queries through a session factory. It never commits.

    Give it the API's read-only session factory, so PostgreSQL rejects any write.
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._availability = _Availability()

    def list_stations(self) -> list[StationSummary]:
        with self._availability.translate(), self._session_factory() as session:
            mapped = _stations(session, None)
        return [station.detail.summary() for station in mapped]

    def list_searchable_stations(self) -> list[SearchableStation]:
        # The list's statement already selects town and river; the list just doesn't show them.
        with self._availability.translate(), self._session_factory() as session:
            mapped = _stations(session, None)
        return [station.detail.searchable() for station in mapped]

    def get_station(self, reference: str) -> StationDetail:
        with self._availability.translate(), self._session_factory() as session:
            return _station(session, reference).detail

    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> list[DailyReading]:
        check_date_range(start, end)
        with self._availability.translate(), self._session_factory() as session:
            station = _station(session, reference)
            measure_ids = [measure.id for measure in station.detail.measures]
            if measure_id is not None:
                if measure_id not in measure_ids:
                    raise MeasureNotFoundError(reference, measure_id)
                measure_ids = [measure_id]
            if not measure_ids:
                return []
            rows = session.execute(
                _DAILY_MAX,
                {
                    "station_id": station.station_id,
                    "measure_ids": measure_ids,
                    "from_ts": datetime.combine(start, time.min, tzinfo=UTC),
                    "to_ts": datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC),
                },
            )
            return [DailyReading(row.day, row.measure_id, row.max_value) for row in rows]


class _Availability:
    """Turns "can't reach the database" into `ReadModelUnavailableError`, and logs outages.

    Only `OperationalError` (refused, timed out, dropped), `InterfaceError` (connection
    already closed) and SQLAlchemy's pool `TimeoutError` (every pooled connection stayed busy
    for the whole pool timeout) count. Anything else, such as a changed schema, is a fault to
    fix and is left to propagate.

    The first failure of an outage is a warning; repeats are debug, so an outage doesn't log a
    warning per request. The first success afterwards logs that the store is back. Calls run in
    several threads, so two requests racing at the start of an outage may both warn; that is
    harmless.
    """

    def __init__(self) -> None:
        self._down = False

    @contextmanager
    def translate(self) -> Iterator[None]:
        try:
            yield
        except (OperationalError, InterfaceError, PoolTimeoutError) as error:
            level = logging.DEBUG if self._down else logging.WARNING
            self._down = True
            logger.log(
                level,
                "Station read model unavailable: %s: %s",
                type(error).__name__,
                _summary(error),
            )
            raise ReadModelUnavailableError from error
        if self._down:
            self._down = False
            logger.info("Station read model available again")


def _summary(error: SQLAlchemyError) -> str:
    """The driver's message on one line, without SQLAlchemy's SQL echo and help link.

    A copy of the adapter's helper: `views` and `adapters` are independent layers.
    The driver's message names the host but never the password.
    """
    detail = error.orig if isinstance(error, DBAPIError) else error
    return " ".join(str(detail).split())


def _station(session: Session, reference: str) -> MappedStation:
    if "\x00" in reference:
        # PostgreSQL text can't hold NUL, so no station has this reference, and psycopg would
        # refuse to send it (DataError). Not found, without a query.
        raise StationNotFoundError(reference)
    mapped = _stations(session, reference)
    if not mapped:
        raise StationNotFoundError(reference)
    return mapped[0]


def _stations(session: Session, reference: str | None) -> Sequence[MappedStation]:
    if reference is None:
        result = session.execute(_LIST_STATIONS)
    else:
        result = session.execute(_GET_STATION, {"reference": reference})
    return map_station_rows(_station_row(row) for row in result)


def _station_row(row: Row[Any]) -> StationRow:
    measure = None
    if row.type_id is not None:
        measure = MeasureRow(
            id=row.type_id,
            measure=row.measure,
            parameter=row.parameter,
            qualifier=row.qualifier,
            datum_type=row.datum_type,
            period=row.period,
            unit_name=row.unit_name,
            value_type=row.value_type,
        )
    return StationRow(
        id=row.id,
        station_reference=row.station_reference,
        label=row.label,
        town=row.town,
        river_name=row.river_name,
        ea_area_name=row.ea_area_name,
        ea_region_name=row.ea_region_name,
        lat=row.lat,
        lon=row.lon,
        typical_range_low=row.typical_range_low,
        typical_range_high=row.typical_range_high,
        measure=measure,
    )
