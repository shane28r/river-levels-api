from collections.abc import Sequence
from dataclasses import replace

import pytest
from pydantic import ValidationError

from river_levels.domain.model import DailyReading
from river_levels.entrypoints.api.schemas import (
    DailyMaxValue,
    DailyReadingsResponse,
    LocationSchema,
    MeasureDailyReadings,
    StationListResponse,
    StationResponse,
    StationSearchResponse,
    StationSearchResult,
)
from river_levels.entrypoints.api.search_query import SearchQuery
from river_levels.views import SearchableStation, SearchHit, SearchResult, StationDetail
from tests.integration.views.seed_data import (
    DAILY_MAXIMA,
    DEC_1,
    DEC_3,
    FLOW_102,
    LEVEL_101,
    STATIONS,
    T1001,
    T1002,
    T1003,
    T1007,
    T1008,
)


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


# Daily readings


def _daily(
    station: StationDetail, readings: Sequence[DailyReading], measure_id: str | None = None
) -> DailyReadingsResponse:
    return DailyReadingsResponse.from_results(
        station, readings, start=DEC_1, end=DEC_3, measure_id=measure_id
    )


def test_daily_readings_are_grouped_by_measure_in_the_stations_order() -> None:
    response = _daily(T1001, DAILY_MAXIMA)

    assert response.model_dump(mode="json") == {
        "reference": "T1001",
        "start": "2026-12-01",
        "end": "2026-12-03",
        "measures": [
            {
                "id": FLOW_102,
                "parameter": "flow",
                "qualifier": None,
                "unit": "m3/s",
                "readings": [{"date": "2026-12-01", "max_value": 12.5}],
            },
            {
                "id": LEVEL_101,
                "parameter": "level",
                "qualifier": "Stage",
                "unit": "mASD",
                "readings": [
                    {"date": "2026-12-01", "max_value": 0.9},
                    {"date": "2026-12-02", "max_value": 0.4},
                ],
            },
        ],
    }


def test_the_order_of_measures_comes_from_the_station_not_the_readings() -> None:
    reversed_station = replace(T1001, measures=tuple(reversed(T1001.measures)))

    response = _daily(reversed_station, DAILY_MAXIMA)

    assert [measure.id for measure in response.measures] == [LEVEL_101, FLOW_102]


def test_only_the_asked_for_measure_is_kept() -> None:
    readings = [reading for reading in DAILY_MAXIMA if reading.measure_id == LEVEL_101]

    response = _daily(T1001, readings, LEVEL_101)

    assert [measure.id for measure in response.measures] == [LEVEL_101]
    assert len(response.measures[0].readings) == 2


def test_a_measure_with_no_readings_has_an_empty_tuple() -> None:
    response = _daily(T1001, [])

    assert [(measure.id, measure.readings) for measure in response.measures] == [
        (FLOW_102, ()),
        (LEVEL_101, ()),
    ]


def test_a_station_with_no_measures_has_no_measures() -> None:
    station = StationDetail(reference="B1", label="Bare")

    response = _daily(station, [])

    assert response.measures == ()


def test_a_reading_for_a_measure_the_station_did_not_list_is_left_out() -> None:
    stray = DailyReading(DEC_1, "appeared-later", 3.0)

    response = _daily(T1001, [*DAILY_MAXIMA, stray])

    assert "appeared-later" not in [measure.id for measure in response.measures]
    assert sum(len(measure.readings) for measure in response.measures) == 3


def test_a_daily_readings_schema_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError, match="extra"):
        DailyMaxValue.model_validate({"date": "2026-12-01", "max_value": 1.0, "min_value": 0.5})


def test_a_daily_readings_schema_cannot_be_changed() -> None:
    response = _daily(T1001, DAILY_MAXIMA)

    with pytest.raises(ValidationError, match="frozen"):
        response.reference = "T1002"  # type: ignore[misc]
    with pytest.raises(ValidationError, match="frozen"):
        response.measures[0].readings[0].max_value = 0.0  # type: ignore[misc]


def test_every_daily_readings_field_is_required() -> None:
    with pytest.raises(ValidationError) as excinfo:
        MeasureDailyReadings.model_validate({})

    missing = {error["loc"][0] for error in excinfo.value.errors()}
    assert missing == {"id", "parameter", "qualifier", "unit", "readings"}


# Search


def test_a_search_result_maps_field_for_field() -> None:
    hit = SearchHit(T1007.searchable(), "label")

    assert StationSearchResult.from_hit(hit).model_dump(mode="json") == {
        "reference": "T1007",
        "label": "Ross-on-Wye",
        "town": "Ross-on-Wye",
        "river_name": "River Wye",
        "location": {"latitude": 51.91, "longitude": -2.59},
        "measures": [
            {"id": "T1007-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
        ],
        "matched_on": "label",
    }


def test_a_search_result_keeps_its_nulls_as_keys() -> None:
    hit = SearchHit(SearchableStation(reference="B1", label="Bare"), "reference")

    assert StationSearchResult.from_hit(hit).model_dump(mode="json") == {
        "reference": "B1",
        "label": "Bare",
        "town": None,
        "river_name": None,
        "location": None,
        "measures": [],
        "matched_on": "reference",
    }


def test_a_search_response_echoes_the_query_and_limit() -> None:
    query = SearchQuery(text="St Mary", terms=("st", "mary"), limit=5)
    result = SearchResult(total=7, hits=(SearchHit(T1008.searchable(), "label"),))

    response = StationSearchResponse.from_result(query, result).model_dump(mode="json")

    assert {key: response[key] for key in ("query", "limit", "total")} == {
        "query": "St Mary",
        "limit": 5,
        "total": 7,
    }
    assert [entry["reference"] for entry in response["results"]] == ["T1008"]
    assert response["results"][0]["town"] is None


def test_a_search_response_with_no_results() -> None:
    query = SearchQuery(text="zebra", terms=("zebra",), limit=10)

    response = StationSearchResponse.from_result(query, SearchResult(total=0, hits=()))

    assert response.model_dump() == {"query": "zebra", "limit": 10, "total": 0, "results": []}


def test_a_search_result_rejects_extra_fields_and_unknown_matched_on() -> None:
    fields: dict[str, object] = {
        "reference": "B1",
        "label": "Bare",
        "town": None,
        "river_name": None,
        "location": None,
        "measures": [],
        "matched_on": "label",
    }
    with pytest.raises(ValidationError, match="extra"):
        StationSearchResult.model_validate({**fields, "ea_area": "Thames"})
    with pytest.raises(ValidationError, match="matched_on"):
        StationSearchResult.model_validate({**fields, "matched_on": "measure"})
    with pytest.raises(ValidationError, match="town"):
        StationSearchResult.model_validate({k: v for k, v in fields.items() if k != "town"})


def test_a_search_response_cannot_be_changed() -> None:
    response = StationSearchResponse.from_result(
        SearchQuery(text="wye", terms=("wye",), limit=10), SearchResult(total=0, hits=())
    )

    with pytest.raises(ValidationError, match="frozen"):
        response.total = 3  # type: ignore[misc]
