"""Pydantic response models for the HTTP API, kept separate from the domain model.

Each station schema is built from its read model DTO by a `from_dto` (or `from_domain`)
classmethod that names every field, so a new DTO field never appears in a response by accident.
Every field is required, nullable ones included, so every field is always sent, with `null`
when the value is missing.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.config import JsonDict

from river_levels.domain.model import Location, Measure, TypicalRange
from river_levels.views import MeasureSummary, StationDetail, StationSummary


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


def _location(location: Location | None) -> LocationSchema | None:
    return LocationSchema.from_domain(location) if location is not None else None
