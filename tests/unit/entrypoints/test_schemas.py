import pytest
from pydantic import ValidationError

from river_levels.entrypoints.api.schemas import (
    LocationSchema,
    StationListResponse,
    StationResponse,
)
from river_levels.views import StationDetail
from tests.integration.views.seed_data import FLOW_102, LEVEL_101, STATIONS, T1001, T1002, T1003


def test_a_station_maps_field_for_field() -> None:
    assert StationResponse.from_dto(T1001).model_dump(mode="json") == {
        "reference": "T1001",
        "label": "Millbrook Weir",
        "town": "Millbrook",
        "river_name": "River Test",
        "ea_area": "Thames",
        "ea_region": "South East",
        "location": {"latitude": 51.5, "longitude": -0.12},
        "typical_range": {"low": 0.2, "high": 1.5},
        "measures": [
            {
                "id": FLOW_102,
                "parameter": "flow",
                "qualifier": None,
                "datum_type": None,
                "period_seconds": 900,
                "unit": "m3/s",
                "value_type": "instantaneous",
            },
            {
                "id": LEVEL_101,
                "parameter": "level",
                "qualifier": "Stage",
                "datum_type": "mASD",
                "period_seconds": 900,
                "unit": "mASD",
                "value_type": "instantaneous",
            },
        ],
    }


def test_a_missing_typical_range_is_none() -> None:
    assert StationResponse.from_dto(T1002).typical_range is None


def test_a_missing_location_is_none_in_detail_and_summary() -> None:
    assert StationResponse.from_dto(T1003).location is None
    listed = StationListResponse.from_dtos([T1003.summary()])
    assert listed.stations[0].location is None


def test_a_station_with_no_measures_has_an_empty_list() -> None:
    station = StationDetail(reference="B1", label="Bare")

    assert StationResponse.from_dto(station).measures == []
    assert StationListResponse.from_dtos([station.summary()]).stations[0].measures == []


def test_nulls_stay_in_the_json_as_keys() -> None:
    dumped = StationResponse.from_dto(StationDetail(reference="B1", label="Bare")).model_dump()

    for field in ("town", "river_name", "ea_area", "ea_region", "location", "typical_range"):
        assert field in dumped
        assert dumped[field] is None


def test_the_list_keeps_the_read_model_order() -> None:
    listed = StationListResponse.from_dtos([station.summary() for station in STATIONS])

    assert [entry.reference for entry in listed.stations] == [s.reference for s in STATIONS]
    assert [m.id for m in listed.stations[0].measures] == [FLOW_102, LEVEL_101]


def test_an_extra_field_is_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        LocationSchema.model_validate({"latitude": 1.0, "longitude": 2.0, "altitude": 3.0})


def test_a_schema_cannot_be_changed_after_it_is_built() -> None:
    response = StationResponse.from_dto(T1001)

    with pytest.raises(ValidationError, match="frozen"):
        response.label = "Changed"  # type: ignore[misc]


def test_every_field_is_required() -> None:
    with pytest.raises(ValidationError, match="qualifier"):
        StationResponse.model_validate(
            {
                "reference": "B1",
                "label": "Bare",
                "town": None,
                "river_name": None,
                "ea_area": None,
                "ea_region": None,
                "location": None,
                "typical_range": None,
                "measures": [{"id": "m", "parameter": "level"}],
            }
        )
