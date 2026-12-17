"""Turn database rows into read model DTOs.

The database is the Java ingestor's, as it is: no unique references, nullable text, and
sentinels (`-1` for a missing typical range, `0.0` for a missing coordinate) in `NOT NULL`
columns. The rules here decide what each row means. Bad fields become `None`, bad rows are
skipped, and every such case logs a warning, so one bad row never fails a whole query.

This module is pure Python: the rows are plain dataclasses, so the rules are unit-tested
without a database.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import Location, Measure, TypicalRange
from river_levels.views.dtos import StationDetail

logger = logging.getLogger("river_levels.views")

# The Java ingestor stores a missing typical range bound as -1, and a missing coordinate as 0.0.
TYPICAL_RANGE_SENTINEL = -1.0
COORDINATE_SENTINEL = 0.0


@dataclass(frozen=True, slots=True)
class MeasureRow:
    """One `station_reading_type` row."""

    id: int
    measure: str | None
    parameter: str | None
    qualifier: str | None
    datum_type: str | None
    period: int
    unit_name: str | None
    value_type: str | None


@dataclass(frozen=True, slots=True)
class StationRow:
    """One `station` row, joined to one of its reading types, or to none (`measure=None`)."""

    id: int
    station_reference: str | None
    label: str | None
    town: str | None
    river_name: str | None
    ea_area_name: str | None
    ea_region_name: str | None
    lat: float
    lon: float
    typical_range_low: float
    typical_range_high: float
    measure: MeasureRow | None


@dataclass(frozen=True, slots=True)
class MappedStation:
    """A station as the read model returns it, with the database id of the row it came from."""

    station_id: int
    detail: StationDetail


@dataclass(slots=True)
class _Group:
    station: StationRow
    measures: list[MeasureRow] = field(default_factory=list)


def stations_from_rows(rows: Iterable[StationRow]) -> list[StationDetail]:
    """Map rows to one `StationDetail` per reference, ordered by reference."""
    return [mapped.detail for mapped in map_station_rows(rows)]


def map_station_rows(rows: Iterable[StationRow]) -> list[MappedStation]:
    """Like `stations_from_rows`, but keeps the id of the station row each detail came from.

    The daily query needs that id to read only the chosen station's readings.
    """
    groups: dict[int, _Group] = {}
    for row in rows:
        group = groups.setdefault(row.id, _Group(row))
        if row.measure is not None:
            group.measures.append(row.measure)

    # Validity first, so a blank row with the lowest id can't hide a valid duplicate.
    by_reference: dict[str, list[tuple[_Group, str]]] = {}
    for group in groups.values():
        reference = optional_text(group.station.station_reference)
        label = optional_text(group.station.label)
        if reference is None or label is None:
            logger.warning(
                "Skipping station id %d: it has no usable reference or label", group.station.id
            )
            continue
        by_reference.setdefault(reference, []).append((group, label))

    mapped: list[MappedStation] = []
    for reference, candidates in sorted(by_reference.items()):
        chosen = _first_usable(reference, candidates)
        if chosen is None:
            continue
        if len(candidates) > 1:
            logger.warning(
                "Station reference %r is shared by %d rows; using id %d",
                reference,
                len(candidates),
                chosen.station_id,
            )
        mapped.append(chosen)
    return mapped


def _first_usable(reference: str, candidates: list[tuple[_Group, str]]) -> MappedStation | None:
    """The lowest-id candidate that maps, or `None` if none does.

    If the safety net in `_detail` rejects the lowest id, the next one stands in, for the same
    reason the validity check runs before the duplicate check.
    """
    for group, label in sorted(candidates, key=lambda candidate: candidate[0].station.id):
        detail = _detail(reference, label, group)
        if detail is not None:
            return MappedStation(station_id=group.station.id, detail=detail)
    return None


def optional_text(value: str | None) -> str | None:
    """`None` for null, empty or whitespace-only text; otherwise the value as stored."""
    if value is None or not value.strip():
        return None
    return value


def typical_range(reference: str, low: float, high: float) -> TypicalRange | None:
    """`None` if either bound is the sentinel, or if the bounds break the domain's rules."""
    if TYPICAL_RANGE_SENTINEL in (low, high):
        return None
    try:
        return TypicalRange(low=low, high=high)
    except InvalidDomainValueError:
        logger.warning("Station %r has an invalid typical range; treating it as missing", reference)
        return None


def location(reference: str, lat: float, lon: float) -> Location | None:
    """`None` if either coordinate is the sentinel, or if the point is out of range."""
    if COORDINATE_SENTINEL in (lat, lon):
        return None
    try:
        return Location(latitude=lat, longitude=lon)
    except InvalidDomainValueError:
        logger.warning("Station %r has an invalid location; treating it as missing", reference)
        return None


def measures(reference: str, rows: Iterable[MeasureRow]) -> tuple[Measure, ...]:
    """The station's usable measures, one per measure id (lowest row id wins), sorted by id."""
    usable: list[tuple[str, str, MeasureRow]] = []
    for row in rows:
        measure_id = optional_text(row.measure)
        parameter = optional_text(row.parameter)
        if measure_id is None or parameter is None:
            logger.warning(
                "Skipping reading type id %d: it has no usable measure id or parameter", row.id
            )
            continue
        usable.append((measure_id, parameter, row))

    result: list[Measure] = []
    seen: set[str] = set()
    for measure_id, parameter, row in sorted(usable, key=lambda item: (item[0], item[2].id)):
        if measure_id in seen:
            logger.warning(
                "Station %r has more than one reading type for measure %r; using the first",
                reference,
                measure_id,
            )
            continue
        seen.add(measure_id)
        result.append(
            Measure(
                id=measure_id,
                parameter=parameter,
                qualifier=optional_text(row.qualifier),
                datum_type=optional_text(row.datum_type),
                period_seconds=row.period if row.period > 0 else None,
                unit=optional_text(row.unit_name),
                value_type=optional_text(row.value_type),
            )
        )
    return tuple(result)


def _detail(reference: str, label: str, group: _Group) -> StationDetail | None:
    """Build the DTO. A rule the checks above don't anticipate skips the station, not the query."""
    station = group.station
    try:
        return StationDetail(
            reference=reference,
            label=label,
            town=optional_text(station.town),
            river_name=optional_text(station.river_name),
            ea_area=optional_text(station.ea_area_name),
            ea_region=optional_text(station.ea_region_name),
            location=location(reference, station.lat, station.lon),
            typical_range=typical_range(
                reference, station.typical_range_low, station.typical_range_high
            ),
            measures=measures(reference, group.measures),
        )
    except InvalidDomainValueError:
        logger.warning(
            "Skipping station id %d (%r): a value broke a domain rule", station.id, reference
        )
        return None
