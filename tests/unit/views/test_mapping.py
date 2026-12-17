import logging
import math
from dataclasses import replace
from typing import Any

import pytest

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import Location, Measure, TypicalRange
from river_levels.views import StationDetail
from river_levels.views.mapping import MeasureRow, StationRow, map_station_rows, stations_from_rows

LOGGER = "river_levels.views"


def measure_row(**overrides: Any) -> MeasureRow:
    fields: dict[str, Any] = {
        "id": 101,
        "measure": "T1001-level",
        "parameter": "level",
        "qualifier": "Stage",
        "datum_type": "mASD",
        "period": 900,
        "unit_name": "mASD",
        "value_type": "instantaneous",
    }
    fields.update(overrides)
    return MeasureRow(**fields)


def station_row(**overrides: Any) -> StationRow:
    fields: dict[str, Any] = {
        "id": 1,
        "station_reference": "T1001",
        "label": "Millbrook Weir",
        "town": "Millbrook",
        "river_name": "River Test",
        "ea_area_name": "Thames",
        "ea_region_name": "South East",
        "lat": 51.5,
        "lon": -0.12,
        "typical_range_low": 0.2,
        "typical_range_high": 1.5,
        "measure": measure_row(),
    }
    fields.update(overrides)
    return StationRow(**fields)


def only(rows: list[StationRow]) -> StationDetail:
    [detail] = stations_from_rows(rows)
    return detail


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == LOGGER and record.levelno == logging.WARNING
    ]


def test_a_complete_row_maps_every_field() -> None:
    assert only([station_row()]) == StationDetail(
        reference="T1001",
        label="Millbrook Weir",
        town="Millbrook",
        river_name="River Test",
        ea_area="Thames",
        ea_region="South East",
        location=Location(latitude=51.5, longitude=-0.12),
        typical_range=TypicalRange(low=0.2, high=1.5),
        measures=(
            Measure(
                id="T1001-level",
                parameter="level",
                qualifier="Stage",
                datum_type="mASD",
                period_seconds=900,
                unit="mASD",
                value_type="instantaneous",
            ),
        ),
    )


def test_no_rows_gives_no_stations() -> None:
    assert stations_from_rows([]) == []


def test_a_station_without_measures_has_an_empty_tuple() -> None:
    assert only([station_row(measure=None)]).measures == ()


def test_rows_for_one_station_are_grouped_and_measures_sorted_by_id() -> None:
    rows = [
        station_row(measure=measure_row(id=102, measure="T1001-level")),
        station_row(measure=measure_row(id=101, measure="T1001-flow", parameter="flow")),
    ]

    assert [m.id for m in only(rows).measures] == ["T1001-flow", "T1001-level"]


def test_stations_are_ordered_by_reference() -> None:
    rows = [
        station_row(id=2, station_reference="T2"),
        station_row(id=3, station_reference="T10"),
        station_row(id=1, station_reference="T1"),
    ]

    assert [d.reference for d in stations_from_rows(rows)] == ["T1", "T10", "T2"]


def test_map_station_rows_keeps_the_station_id() -> None:
    [mapped] = map_station_rows([station_row(id=42)])

    assert mapped.station_id == 42
    assert mapped.detail.reference == "T1001"


# Typical range


@pytest.mark.parametrize(("low", "high"), [(-1.0, 1.5), (0.2, -1.0), (-1.0, -1.0)])
def test_either_typical_range_sentinel_means_no_range(
    low: float, high: float, caplog: pytest.LogCaptureFixture
) -> None:
    detail = only([station_row(typical_range_low=low, typical_range_high=high)])

    assert detail.typical_range is None
    assert warnings(caplog) == []


@pytest.mark.parametrize(
    ("low", "high"), [(1.0, 1.0), (2.0, 1.0), (math.nan, 1.0), (0.2, math.inf)]
)
def test_an_invalid_typical_range_is_none_with_a_warning(
    low: float, high: float, caplog: pytest.LogCaptureFixture
) -> None:
    detail = only([station_row(typical_range_low=low, typical_range_high=high)])

    assert detail.typical_range is None
    assert warnings(caplog) == [
        "Station 'T1001' has an invalid typical range; treating it as missing"
    ]


# Location


@pytest.mark.parametrize(("lat", "lon"), [(0.0, -0.12), (51.5, 0.0), (0.0, 0.0), (-0.0, 1.0)])
def test_either_coordinate_sentinel_means_no_location(
    lat: float, lon: float, caplog: pytest.LogCaptureFixture
) -> None:
    assert only([station_row(lat=lat, lon=lon)]).location is None
    assert warnings(caplog) == []


@pytest.mark.parametrize(("lat", "lon"), [(91.0, 1.0), (51.5, -181.0), (math.nan, 1.0)])
def test_an_invalid_location_is_none_with_a_warning(
    lat: float, lon: float, caplog: pytest.LogCaptureFixture
) -> None:
    assert only([station_row(lat=lat, lon=lon)]).location is None
    assert warnings(caplog) == ["Station 'T1001' has an invalid location; treating it as missing"]


# Optional text and period


@pytest.mark.parametrize("value", [None, "", "   "])
@pytest.mark.parametrize(
    ("column", "field"),
    [
        ("town", "town"),
        ("river_name", "river_name"),
        ("ea_area_name", "ea_area"),
        ("ea_region_name", "ea_region"),
    ],
)
def test_blank_optional_station_text_becomes_none(
    column: str, field: str, value: str | None
) -> None:
    detail = only([station_row(**{column: value})])

    assert getattr(detail, field) is None


@pytest.mark.parametrize("value", [None, "", " \t"])
@pytest.mark.parametrize(
    ("column", "field"),
    [
        ("qualifier", "qualifier"),
        ("datum_type", "datum_type"),
        ("unit_name", "unit"),
        ("value_type", "value_type"),
    ],
)
def test_blank_optional_measure_text_becomes_none(
    column: str, field: str, value: str | None
) -> None:
    [measure] = only([station_row(measure=measure_row(**{column: value}))]).measures

    assert getattr(measure, field) is None


def test_optional_text_is_kept_as_stored_not_stripped() -> None:
    assert only([station_row(town=" Millbrook ")]).town == " Millbrook "


@pytest.mark.parametrize("period", [0, -900])
def test_a_period_of_zero_or_less_becomes_none(period: int) -> None:
    [measure] = only([station_row(measure=measure_row(period=period))]).measures

    assert measure.period_seconds is None


# Unusable stations and measures


@pytest.mark.parametrize(
    ("column", "value"),
    [("station_reference", None), ("station_reference", " "), ("label", None), ("label", "")],
)
def test_a_station_without_reference_or_label_is_skipped(
    column: str, value: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [station_row(id=7, **{column: value}), station_row(id=8, station_reference="T2")]

    assert [d.reference for d in stations_from_rows(rows)] == ["T2"]
    assert warnings(caplog) == ["Skipping station id 7: it has no usable reference or label"]


def test_a_blank_label_on_the_lowest_id_does_not_hide_a_valid_duplicate(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [station_row(id=4, label=" "), station_row(id=5, label="Kingsmead (second)")]

    assert only(rows).label == "Kingsmead (second)"
    assert warnings(caplog) == ["Skipping station id 4: it has no usable reference or label"]


@pytest.mark.parametrize(
    ("column", "value"),
    [("measure", None), ("measure", ""), ("parameter", None), ("parameter", " ")],
)
def test_a_measure_without_id_or_parameter_is_skipped(
    column: str, value: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [
        station_row(measure=measure_row(id=101, **{column: value})),
        station_row(measure=measure_row(id=102, measure="T1001-flow", parameter="flow")),
    ]

    assert [m.id for m in only(rows).measures] == ["T1001-flow"]
    assert warnings(caplog) == [
        "Skipping reading type id 101: it has no usable measure id or parameter"
    ]


# Duplicates


def test_duplicate_references_use_the_lowest_id_and_warn_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [
        station_row(id=9, label="Third", measure=measure_row(id=901, measure="c")),
        station_row(id=4, label="First", measure=measure_row(id=401, measure="a")),
        station_row(id=5, label="Second", measure=measure_row(id=501, measure="b")),
    ]

    [mapped] = map_station_rows(rows)

    assert mapped.station_id == 4
    assert mapped.detail.label == "First"
    assert [m.id for m in mapped.detail.measures] == ["a"]
    assert warnings(caplog) == ["Station reference 'T1001' is shared by 3 rows; using id 4"]


def test_a_duplicate_measure_id_uses_the_lowest_type_id_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [
        station_row(measure=measure_row(id=900, unit_name="later")),
        station_row(measure=measure_row(id=101, unit_name="first")),
    ]

    [measure] = only(rows).measures

    assert measure.unit == "first"
    assert warnings(caplog) == [
        "Station 'T1001' has more than one reading type for measure 'T1001-level'; using the first"
    ]


# Safety net


def test_a_domain_rule_the_mapping_does_not_anticipate_skips_only_that_station(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real_detail = StationDetail

    def strict_detail(**fields: Any) -> StationDetail:
        if fields["reference"] == "T1":
            raise InvalidDomainValueError("a rule added later")
        return real_detail(**fields)

    monkeypatch.setattr("river_levels.views.mapping.StationDetail", strict_detail)
    rows = [station_row(id=1, station_reference="T1"), station_row(id=2, station_reference="T2")]

    assert [d.reference for d in stations_from_rows(rows)] == ["T2"]
    assert warnings(caplog) == ["Skipping station id 1 ('T1'): a value broke a domain rule"]


def test_rows_are_not_changed() -> None:
    row = station_row()
    copy = replace(row)

    stations_from_rows([row])

    assert row == copy


def test_a_duplicate_stands_in_when_the_lowest_id_breaks_a_domain_rule(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real_detail = StationDetail

    def strict_detail(**fields: Any) -> StationDetail:
        if fields["label"] == "First":
            raise InvalidDomainValueError("a rule added later")
        return real_detail(**fields)

    monkeypatch.setattr("river_levels.views.mapping.StationDetail", strict_detail)
    rows = [station_row(id=4, label="First"), station_row(id=5, label="Second")]

    [mapped] = map_station_rows(rows)

    assert (mapped.station_id, mapped.detail.label) == (5, "Second")
    assert warnings(caplog) == [
        "Skipping station id 4 ('T1001'): a value broke a domain rule",
        "Station reference 'T1001' is shared by 2 rows; using id 5",
    ]
