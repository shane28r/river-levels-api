import dataclasses
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from river_levels.domain.exceptions import InvalidDomainValueError, MeasureNotFoundError
from river_levels.domain.model import LevelStatus, Measure, Station, TypicalRange

MakeStation = Callable[..., Station]
MakeMeasure = Callable[..., Measure]

FLOW_ID = "E24805-flow--i-15_min-m3_s"


def test_holds_all_fields(make_station: MakeStation, make_measure: MakeMeasure) -> None:
    station = make_station()

    assert station.reference == "E24805"
    assert station.label == "Bourn Brook"
    assert station.town == "Bourn"
    assert station.river_name == "Bourn Brook"
    assert station.ea_area == "Anglian - Cambridgeshire and Bedfordshire"
    assert station.ea_region == "Anglian"
    assert station.location is not None
    assert station.typical_range == TypicalRange(low=2.0, high=4.0)
    assert station.measures == (make_measure(),)


def test_optional_fields_default_to_none_and_measures_to_empty() -> None:
    station = Station(reference="E24805", label="Bourn Brook")

    assert station.town is None
    assert station.river_name is None
    assert station.ea_area is None
    assert station.ea_region is None
    assert station.location is None
    assert station.typical_range is None
    assert station.measures == ()


@pytest.mark.parametrize("blank", ["", "  ", "\n"])
def test_rejects_blank_reference(make_station: MakeStation, blank: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"Station\.reference must not be blank"):
        make_station(reference=blank)


@pytest.mark.parametrize("blank", ["", "  "])
def test_rejects_blank_label(make_station: MakeStation, blank: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"Station\.label must not be blank"):
        make_station(label=blank)


def test_measures_keep_the_given_order(
    make_station: MakeStation, make_measure: MakeMeasure
) -> None:
    flow = make_measure(id=FLOW_ID, parameter="flow", unit="m3/s")
    level = make_measure()

    assert make_station(measures=(flow, level)).measures == (flow, level)


def test_is_immutable(make_station: MakeStation) -> None:
    station = make_station()

    with pytest.raises(dataclasses.FrozenInstanceError):
        station.label = "Renamed"  # type: ignore[misc]


def test_rejects_duplicate_measure_ids_naming_station_and_measure(
    make_station: MakeStation, make_measure: MakeMeasure
) -> None:
    duplicate = make_measure(unit="mASD")

    with pytest.raises(InvalidDomainValueError) as excinfo:
        make_station(measures=(make_measure(), duplicate))

    assert "'E24805'" in str(excinfo.value)
    assert "'E24805-level-stage-i-15_min-mAOD'" in str(excinfo.value)


def test_measure_returns_the_matching_measure(
    make_station: MakeStation, make_measure: MakeMeasure
) -> None:
    flow = make_measure(id=FLOW_ID, parameter="flow")
    station = make_station(measures=(make_measure(), flow))

    assert station.measure(FLOW_ID) is flow


def test_measure_raises_measure_not_found_for_an_unknown_id(make_station: MakeStation) -> None:
    station = make_station()

    with pytest.raises(MeasureNotFoundError) as excinfo:
        station.measure("missing")

    assert excinfo.value.station_reference == "E24805"
    assert excinfo.value.measure_id == "missing"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1.0, LevelStatus.LOW), (3.0, LevelStatus.NORMAL), (5.0, LevelStatus.HIGH)],
)
def test_level_status_classifies_against_the_typical_range(
    make_station: MakeStation, value: float, expected: LevelStatus
) -> None:
    assert make_station().level_status(value) is expected


def test_level_status_is_unknown_without_a_typical_range(make_station: MakeStation) -> None:
    assert make_station(typical_range=None).level_status(3.0) is LevelStatus.UNKNOWN


def test_level_status_is_unknown_without_a_value(make_station: MakeStation) -> None:
    assert make_station().level_status(None) is LevelStatus.UNKNOWN


def test_level_status_rejects_non_finite_values(make_station: MakeStation) -> None:
    with pytest.raises(InvalidDomainValueError):
        make_station().level_status(float("nan"))


def test_stations_with_the_same_reference_are_equal_and_hash_the_same(
    make_station: MakeStation,
) -> None:
    first = make_station()
    second = make_station(label="Bourn Brook at Caldecote", typical_range=None, measures=())

    assert first == second
    assert hash(first) == hash(second)
    assert len({first, second}) == 1


def test_stations_with_different_references_are_not_equal(make_station: MakeStation) -> None:
    assert make_station() != make_station(reference="E13880")


def test_a_station_is_not_equal_to_other_types(make_station: MakeStation) -> None:
    assert make_station() != "E24805"


# Properties

measure_ids = st.text(
    alphabet=st.characters(categories=["L", "N"], include_characters="-_"), min_size=1
)


@given(st.lists(measure_ids, unique=True, max_size=20))
def test_measure_returns_every_measure_the_station_was_built_with(ids: list[str]) -> None:
    measures = tuple(Measure(id=measure_id, parameter="level") for measure_id in ids)
    station = Station(reference="E24805", label="Bourn Brook", measures=measures)

    for measure in measures:
        assert station.measure(measure.id) is measure


@pytest.mark.parametrize("field_name", ["town", "river_name", "ea_area", "ea_region"])
@pytest.mark.parametrize("blank", ["", "  "])
def test_rejects_blank_optional_text(
    make_station: MakeStation, field_name: str, blank: str
) -> None:
    with pytest.raises(InvalidDomainValueError, match=rf"Station\.{field_name} must not be blank"):
        make_station(**{field_name: blank})


def test_measures_given_as_a_list_are_stored_as_a_tuple(make_measure: MakeMeasure) -> None:
    given_measures = [make_measure()]
    station = Station(reference="E24805", label="Bourn Brook", measures=given_measures)  # type: ignore[arg-type]
    given_measures.append(make_measure(id=FLOW_ID, parameter="flow"))

    assert station.measures == (make_measure(),)


def test_converts_to_a_dict_with_only_its_own_fields(make_station: MakeStation) -> None:
    assert set(dataclasses.asdict(make_station())) == {
        "reference",
        "label",
        "town",
        "river_name",
        "ea_area",
        "ea_region",
        "location",
        "typical_range",
        "measures",
    }
