"""Pydantic response models for the HTTP API, kept separate from the domain model.

Each station schema is built from its read model DTO by a `from_dto` (or `from_domain`)
classmethod that names every field, so a new DTO field never appears in a response by accident.
Every field is required, nullable ones included, so every field is always sent, with `null`
when the value is missing.
"""

import datetime
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.config import JsonDict

from river_levels.domain.model import DailyReading, Location, Measure, TypicalRange
from river_levels.entrypoints.api.search_query import SearchQuery
from river_levels.views import (
    MatchedOn,
    MeasureSummary,
    SearchHit,
    SearchResult,
    StationDetail,
    StationSummary,
)


class HealthResponse(BaseModel):
    """Liveness information about the running API process."""

    status: Literal["ok"]
    version: str
    environment: str


class ReadinessResponse(BaseModel):
    """Whether the API can serve requests, with the result of each dependency check."""

    status: Literal["ready", "not_ready"]
    checks: dict[str, Literal["ok", "unavailable"]]


class ApiSchema(BaseModel):
    """Base for response bodies: no extra fields, and immutable once built."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# Example values, from seed station T1001, shown in the OpenAPI document.
_LEVEL_MEASURE_ID = "T1001-level-stage-i-15_min-mASD"
_FLOW_MEASURE_ID = "T1001-flow--i-15_min-m3_s"
_LOCATION_EXAMPLE: JsonDict = {"latitude": 51.5, "longitude": -0.12}
_MEASURE_SUMMARY_EXAMPLE: JsonDict = {
    "id": _LEVEL_MEASURE_ID,
    "parameter": "level",
    "qualifier": "Stage",
}
_MEASURE_EXAMPLE: JsonDict = {
    "id": _LEVEL_MEASURE_ID,
    "parameter": "level",
    "qualifier": "Stage",
    "datum_type": "mASD",
    "period_seconds": 900,
    "unit": "mASD",
    "value_type": "instantaneous",
}
_STATION_SUMMARY_EXAMPLE: JsonDict = {
    "reference": "T1001",
    "label": "Millbrook Weir",
    "location": _LOCATION_EXAMPLE,
    "measures": [_MEASURE_SUMMARY_EXAMPLE],
}
_STATION_EXAMPLE: JsonDict = {
    "reference": "T1001",
    "label": "Millbrook Weir",
    "town": "Millbrook",
    "river_name": "River Test",
    "ea_area": "Thames",
    "ea_region": "South East",
    "location": _LOCATION_EXAMPLE,
    "typical_range": {"low": 0.2, "high": 1.5},
    "measures": [_MEASURE_EXAMPLE],
}


class LocationSchema(ApiSchema):
    """Where a station is, in WGS 84 degrees."""

    model_config = ConfigDict(json_schema_extra={"examples": [_LOCATION_EXAMPLE]})

    latitude: float
    longitude: float

    @classmethod
    def from_domain(cls, location: Location) -> "LocationSchema":
        return cls(latitude=location.latitude, longitude=location.longitude)


class TypicalRangeSchema(ApiSchema):
    """The band a station's level usually stays within, in the level measure's unit."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"low": 0.2, "high": 1.5}]})

    low: float
    high: float

    @classmethod
    def from_domain(cls, typical_range: TypicalRange) -> "TypicalRangeSchema":
        return cls(low=typical_range.low, high=typical_range.high)


class MeasureSummarySchema(ApiSchema):
    """What the station list shows about one measure."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MEASURE_SUMMARY_EXAMPLE]})

    id: str
    parameter: str
    qualifier: str | None

    @classmethod
    def from_dto(cls, measure: MeasureSummary) -> "MeasureSummarySchema":
        return cls(id=measure.id, parameter=measure.parameter, qualifier=measure.qualifier)


class StationSummarySchema(ApiSchema):
    """One entry in the station list."""

    model_config = ConfigDict(json_schema_extra={"examples": [_STATION_SUMMARY_EXAMPLE]})

    reference: str
    label: str
    location: LocationSchema | None
    measures: list[MeasureSummarySchema]

    @classmethod
    def from_dto(cls, station: StationSummary) -> "StationSummarySchema":
        return cls(
            reference=station.reference,
            label=station.label,
            location=_location(station.location),
            measures=[MeasureSummarySchema.from_dto(measure) for measure in station.measures],
        )


class StationListResponse(ApiSchema):
    """Every station, ordered by reference. Wrapped in an object so fields can be added."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"stations": [_STATION_SUMMARY_EXAMPLE]}]}
    )

    stations: list[StationSummarySchema]

    @classmethod
    def from_dtos(cls, stations: Sequence[StationSummary]) -> "StationListResponse":
        return cls(stations=[StationSummarySchema.from_dto(station) for station in stations])


class MeasureSchema(ApiSchema):
    """One measure (time series) of a station, in full."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MEASURE_EXAMPLE]})

    id: str
    parameter: str
    qualifier: str | None
    datum_type: str | None
    period_seconds: int | None
    unit: str | None
    value_type: str | None

    @classmethod
    def from_domain(cls, measure: Measure) -> "MeasureSchema":
        return cls(
            id=measure.id,
            parameter=measure.parameter,
            qualifier=measure.qualifier,
            datum_type=measure.datum_type,
            period_seconds=measure.period_seconds,
            unit=measure.unit,
            value_type=measure.value_type,
        )


class StationResponse(ApiSchema):
    """One station in full: its details, typical range and every measure."""

    model_config = ConfigDict(json_schema_extra={"examples": [_STATION_EXAMPLE]})

    reference: str
    label: str
    town: str | None
    river_name: str | None
    ea_area: str | None
    ea_region: str | None
    location: LocationSchema | None
    typical_range: TypicalRangeSchema | None
    measures: list[MeasureSchema]

    @classmethod
    def from_dto(cls, station: StationDetail) -> "StationResponse":
        typical_range = station.typical_range
        return cls(
            reference=station.reference,
            label=station.label,
            town=station.town,
            river_name=station.river_name,
            ea_area=station.ea_area,
            ea_region=station.ea_region,
            location=_location(station.location),
            typical_range=(
                TypicalRangeSchema.from_domain(typical_range) if typical_range is not None else None
            ),
            measures=[MeasureSchema.from_domain(measure) for measure in station.measures],
        )


_LEVEL_DAILY_EXAMPLE: JsonDict = {
    "id": _LEVEL_MEASURE_ID,
    "parameter": "level",
    "qualifier": "Stage",
    "unit": "mASD",
    "readings": [
        {"date": "2026-12-01", "max_value": 0.9},
        {"date": "2026-12-02", "max_value": 0.4},
    ],
}
_DAILY_READINGS_EXAMPLE: JsonDict = {
    "reference": "T1001",
    "start": "2026-12-01",
    "end": "2026-12-02",
    "measures": [
        {
            "id": _FLOW_MEASURE_ID,
            "parameter": "flow",
            "qualifier": None,
            "unit": "m3/s",
            "readings": [{"date": "2026-12-01", "max_value": 12.5}],
        },
        _LEVEL_DAILY_EXAMPLE,
    ],
}


class DailyMaxValue(ApiSchema):
    """The highest value of one measure on one UTC day."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"date": "2026-12-01", "max_value": 0.9}]}
    )

    # The field is called date, so its type is written datetime.date to avoid the clash.
    date: datetime.date
    max_value: float


class MeasureDailyReadings(ApiSchema):
    """One measure of the station, with what its values mean and its daily maxima by date.

    ``readings`` is empty when the measure has no readings in the range.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [_LEVEL_DAILY_EXAMPLE]})

    id: str
    parameter: str
    qualifier: str | None
    unit: str | None
    readings: tuple[DailyMaxValue, ...]


class DailyReadingsResponse(ApiSchema):
    """Daily maxima of a station's measures from ``start`` to ``end`` (UTC days, inclusive).

    ``start`` and ``end`` are the dates used, so defaults are visible. Measures come in the
    station's order; days with no readings are left out.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [_DAILY_READINGS_EXAMPLE]})

    reference: str
    start: datetime.date
    end: datetime.date
    measures: tuple[MeasureDailyReadings, ...]

    @classmethod
    def from_results(
        cls,
        station: StationDetail,
        readings: Sequence[DailyReading],
        *,
        start: datetime.date,
        end: datetime.date,
        measure_id: str | None,
    ) -> "DailyReadingsResponse":
        """Group ``readings`` under the station's measures, for the range ``start`` to ``end``.

        The station's measures decide what is listed: with ``measure_id`` set, only that one.
        A reading for a measure the station didn't list is left out.
        """
        by_measure: dict[str, list[DailyMaxValue]] = {}
        for reading in readings:
            by_measure.setdefault(reading.measure_id, []).append(
                DailyMaxValue(date=reading.day, max_value=reading.max_value)
            )
        return cls(
            reference=station.reference,
            start=start,
            end=end,
            measures=tuple(
                MeasureDailyReadings(
                    id=measure.id,
                    parameter=measure.parameter,
                    qualifier=measure.qualifier,
                    unit=measure.unit,
                    readings=tuple(by_measure.get(measure.id, ())),
                )
                for measure in station.measures
                if measure_id is None or measure.id == measure_id
            ),
        )


# Example values, from seed stations T1009 and T1007, shown in the OpenAPI document.
_SEARCH_RESULT_EXAMPLE: JsonDict = {
    "reference": "T1009",
    "label": "Wyebridge",
    "town": "Hay",
    "river_name": "River Wye",
    "location": {"latitude": 52.07, "longitude": -3.13},
    "measures": [
        {"id": "T1009-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
    ],
    "matched_on": "label",
}
_SEARCH_EXAMPLE: JsonDict = {
    "query": "wye",
    "limit": 2,
    "total": 2,
    "results": [
        _SEARCH_RESULT_EXAMPLE,
        {
            "reference": "T1007",
            "label": "Ross-on-Wye",
            "town": "Ross-on-Wye",
            "river_name": "River Wye",
            "location": {"latitude": 51.91, "longitude": -2.59},
            "measures": [
                {
                    "id": "T1007-level-stage-i-15_min-mASD",
                    "parameter": "level",
                    "qualifier": "Stage",
                }
            ],
            "matched_on": "label",
        },
    ],
}


class StationSearchResult(ApiSchema):
    """One matching station: what a result row shows, and the field the best match was in.

    ``location`` and ``measures`` have the station list's shapes.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [_SEARCH_RESULT_EXAMPLE]})

    reference: str
    label: str
    town: str | None
    river_name: str | None
    location: LocationSchema | None
    measures: list[MeasureSummarySchema]
    matched_on: MatchedOn

    @classmethod
    def from_hit(cls, hit: SearchHit) -> "StationSearchResult":
        station = hit.station
        return cls(
            reference=station.reference,
            label=station.label,
            town=station.town,
            river_name=station.river_name,
            location=_location(station.location),
            measures=[MeasureSummarySchema.from_dto(measure) for measure in station.measures],
            matched_on=hit.matched_on,
        )


class StationSearchResponse(ApiSchema):
    """The best matches for ``query``, best first, at most ``limit`` of them.

    ``query`` is the normalised text searched for and ``limit`` the limit used, so a client can
    drop a response to an older query. ``total`` counts every match, before the limit.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [_SEARCH_EXAMPLE]})

    query: str
    limit: int
    total: int
    results: list[StationSearchResult]

    @classmethod
    def from_result(cls, query: SearchQuery, result: SearchResult) -> "StationSearchResponse":
        return cls(
            query=query.text,
            limit=query.limit,
            total=result.total,
            results=[StationSearchResult.from_hit(hit) for hit in result.hits],
        )


def _location(location: Location | None) -> LocationSchema | None:
    return LocationSchema.from_domain(location) if location is not None else None
