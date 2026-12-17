from collections.abc import Callable

import pytest

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import Measure

MakeMeasure = Callable[..., Measure]


def test_holds_all_fields(make_measure: MakeMeasure) -> None:
    measure = make_measure()

    assert measure.id == "E24805-level-stage-i-15_min-mAOD"
    assert measure.parameter == "level"
    assert measure.qualifier == "Stage"
    assert measure.datum_type == "http://environment.data.gov.uk/flood-monitoring/def/core/datumAOD"
    assert measure.period_seconds == 900
    assert measure.unit == "mAOD"
    assert measure.value_type == "instantaneous"


def test_optional_fields_default_to_none() -> None:
    measure = Measure(id="E24805-flow--i-15_min-m3_s", parameter="flow")

    assert measure.qualifier is None
    assert measure.datum_type is None
    assert measure.period_seconds is None
    assert measure.unit is None
    assert measure.value_type is None


@pytest.mark.parametrize("blank", ["", " ", "\t\n"])
def test_rejects_blank_id(make_measure: MakeMeasure, blank: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"Measure\.id must not be blank"):
        make_measure(id=blank)


@pytest.mark.parametrize("blank", ["", "   "])
def test_rejects_blank_parameter(make_measure: MakeMeasure, blank: str) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"Measure\.parameter must not be blank"):
        make_measure(parameter=blank)


@pytest.mark.parametrize("period", [0, -900])
def test_rejects_non_positive_period(make_measure: MakeMeasure, period: int) -> None:
    with pytest.raises(InvalidDomainValueError, match="period_seconds must be a positive integer"):
        make_measure(period_seconds=period)


def test_accepts_a_one_second_period(make_measure: MakeMeasure) -> None:
    assert make_measure(period_seconds=1).period_seconds == 1


def test_measures_with_the_same_fields_are_equal(make_measure: MakeMeasure) -> None:
    assert make_measure() == make_measure()
    assert make_measure() != make_measure(unit="mASD")


def test_fields_are_keyword_only() -> None:
    with pytest.raises(TypeError):
        Measure("E1-level", "level")  # type: ignore[call-arg]


@pytest.mark.parametrize("field_name", ["qualifier", "datum_type", "unit", "value_type"])
@pytest.mark.parametrize("blank", ["", "  "])
def test_rejects_blank_optional_text(
    make_measure: MakeMeasure, field_name: str, blank: str
) -> None:
    with pytest.raises(InvalidDomainValueError, match=rf"Measure\.{field_name} must not be blank"):
        make_measure(**{field_name: blank})


def test_rejects_a_boolean_period(make_measure: MakeMeasure) -> None:
    with pytest.raises(InvalidDomainValueError, match="period_seconds must be a positive integer"):
        make_measure(period_seconds=True)
