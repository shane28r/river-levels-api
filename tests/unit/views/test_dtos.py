from typing import Any

import pytest

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import Location, Measure, TypicalRange
from river_levels.views import MeasureSummary, SearchableStation, StationDetail, StationSummary

LEVEL = Measure(id="T1-level", parameter="level", qualifier="Stage", unit="mASD")
FLOW = Measure(id="T1-flow", parameter="flow")


def build_detail(**overrides: Any) -> StationDetail:
    fields: dict[str, Any] = {
        "reference": "T1",
        "label": "Millbrook Weir",
        "town": "Millbrook",
        "location": Location(latitude=51.5, longitude=-0.12),
        "typical_range": TypicalRange(low=0.2, high=1.5),
        "measures": (FLOW, LEVEL),
    }
    fields.update(overrides)
    return StationDetail(**fields)


@pytest.mark.parametrize("field", ["reference", "label"])
@pytest.mark.parametrize("value", ["", "   "])
def test_detail_rejects_blank_reference_or_label(field: str, value: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=field):
        build_detail(**{field: value})


@pytest.mark.parametrize("field", ["reference", "label"])
@pytest.mark.parametrize("value", ["", "\t"])
def test_summary_rejects_blank_reference_or_label(field: str, value: str) -> None:
    fields: dict[str, Any] = {"reference": "T1", "label": "Millbrook Weir", field: value}
    with pytest.raises(InvalidDomainValueError, match=field):
        StationSummary(**fields)


@pytest.mark.parametrize("field", ["id", "parameter"])
def test_measure_summary_rejects_blank_id_or_parameter(field: str) -> None:
    fields = {"id": "T1-level", "parameter": "level", field: " "}
    with pytest.raises(InvalidDomainValueError, match=field):
        MeasureSummary(**fields)


@pytest.mark.parametrize("field", ["town", "river_name", "ea_area", "ea_region"])
@pytest.mark.parametrize("value", ["", "   "])
def test_detail_rejects_blank_optional_text(field: str, value: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=rf"StationDetail\.{field}"):
        build_detail(**{field: value})


@pytest.mark.parametrize("value", ["", "   "])
def test_measure_summary_rejects_a_blank_qualifier(value: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"MeasureSummary\.qualifier"):
        MeasureSummary(id="T1-level", parameter="level", qualifier=value)


def test_measures_given_as_a_list_are_stored_as_a_tuple() -> None:
    measures = [FLOW, LEVEL]
    detail = build_detail(measures=measures)
    summary_measures = [MeasureSummary.from_measure(FLOW)]
    summary = StationSummary(
        reference="T1",
        label="x",
        measures=summary_measures,  # type: ignore[arg-type]  # a list, on purpose
    )

    measures.clear()
    summary_measures.clear()

    assert detail.measures == (FLOW, LEVEL)
    assert summary.measures == (MeasureSummary.from_measure(FLOW),)


def test_detail_rejects_duplicate_measure_ids() -> None:
    with pytest.raises(InvalidDomainValueError, match="T1-level"):
        build_detail(measures=(LEVEL, Measure(id="T1-level", parameter="flow")))


def test_summary_rejects_duplicate_measure_ids() -> None:
    summary = MeasureSummary.from_measure(LEVEL)
    with pytest.raises(InvalidDomainValueError, match="T1-level"):
        StationSummary(reference="T1", label="x", measures=(summary, summary))


def test_summary_keeps_reference_label_location_and_measure_order() -> None:
    detail = build_detail()

    assert detail.summary() == StationSummary(
        reference="T1",
        label="Millbrook Weir",
        location=Location(latitude=51.5, longitude=-0.12),
        measures=(
            MeasureSummary(id="T1-flow", parameter="flow"),
            MeasureSummary(id="T1-level", parameter="level", qualifier="Stage"),
        ),
    )


def test_summary_of_a_station_without_location_or_measures() -> None:
    detail = build_detail(location=None, measures=())

    assert detail.summary() == StationSummary(reference="T1", label="Millbrook Weir")


def test_measure_summary_from_measure_copies_id_parameter_and_qualifier() -> None:
    assert MeasureSummary.from_measure(LEVEL) == MeasureSummary(
        id="T1-level", parameter="level", qualifier="Stage"
    )


def test_equality_is_field_wise() -> None:
    assert build_detail() == build_detail()
    assert build_detail() != build_detail(town=None)
    assert hash(build_detail()) == hash(build_detail())


def test_dtos_are_immutable() -> None:
    detail = build_detail()
    with pytest.raises(AttributeError):
        detail.label = "Other"  # type: ignore[misc]


@pytest.mark.parametrize("field", ["reference", "label"])
@pytest.mark.parametrize("value", ["", "  "])
def test_searchable_rejects_blank_reference_or_label(field: str, value: str) -> None:
    fields: dict[str, Any] = {"reference": "T1", "label": "Millbrook Weir", field: value}
    with pytest.raises(InvalidDomainValueError, match=rf"SearchableStation\.{field}"):
        SearchableStation(**fields)


@pytest.mark.parametrize("field", ["town", "river_name"])
@pytest.mark.parametrize("value", ["", "\t"])
def test_searchable_rejects_blank_town_or_river(field: str, value: str) -> None:
    fields: dict[str, Any] = {"reference": "T1", "label": "Millbrook Weir", field: value}
    with pytest.raises(InvalidDomainValueError, match=rf"SearchableStation\.{field}"):
        SearchableStation(**fields)


def test_searchable_rejects_duplicate_measure_ids() -> None:
    summary = MeasureSummary.from_measure(LEVEL)
    with pytest.raises(InvalidDomainValueError, match="T1-level"):
        SearchableStation(reference="T1", label="x", measures=(summary, summary))


def test_searchable_copies_measures_into_a_tuple() -> None:
    measures = [MeasureSummary.from_measure(LEVEL)]
    station = SearchableStation(
        reference="T1",
        label="x",
        measures=measures,  # type: ignore[arg-type]  # a list, on purpose
    )

    measures.clear()

    assert station.measures == (MeasureSummary.from_measure(LEVEL),)


def test_searchable_keeps_the_names_location_and_measure_order() -> None:
    detail = build_detail(river_name="River Mill")

    assert detail.searchable() == SearchableStation(
        reference="T1",
        label="Millbrook Weir",
        town="Millbrook",
        river_name="River Mill",
        location=Location(latitude=51.5, longitude=-0.12),
        measures=(
            MeasureSummary(id="T1-flow", parameter="flow"),
            MeasureSummary(id="T1-level", parameter="level", qualifier="Stage"),
        ),
    )


def test_searchable_of_a_station_with_nothing_optional() -> None:
    detail = build_detail(town=None, location=None, measures=())

    assert detail.searchable() == SearchableStation(reference="T1", label="Millbrook Weir")
