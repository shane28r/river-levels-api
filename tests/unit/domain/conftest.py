"""Factories for domain tests.

Defaults follow the Bourn Brook station (E24805) used by the Java model's TestDataBuilder.
The default measure id follows the EA notation for that station.
Tests override only the fields they care about.
"""

from collections.abc import Callable
from typing import Any

import pytest

from river_levels.domain.model import Location, Measure, Station, TypicalRange

DEFAULT_MEASURE_ID = "E24805-level-stage-i-15_min-mAOD"


def build_measure(**overrides: Any) -> Measure:
    fields: dict[str, Any] = {
        "id": DEFAULT_MEASURE_ID,
        "parameter": "level",
        "qualifier": "Stage",
        "datum_type": "http://environment.data.gov.uk/flood-monitoring/def/core/datumAOD",
        "period_seconds": 900,
        "unit": "mAOD",
        "value_type": "instantaneous",
    }
    fields.update(overrides)
    return Measure(**fields)


def build_station(**overrides: Any) -> Station:
    fields: dict[str, Any] = {
        "reference": "E24805",
        "label": "Bourn Brook",
        "town": "Bourn",
        "river_name": "Bourn Brook",
        "ea_area": "Anglian - Cambridgeshire and Bedfordshire",
        "ea_region": "Anglian",
        "location": Location(latitude=52.192643, longitude=-0.064443),
        "typical_range": TypicalRange(low=2.0, high=4.0),
        "measures": (build_measure(),),
    }
    fields.update(overrides)
    return Station(**fields)


@pytest.fixture
def make_measure() -> Callable[..., Measure]:
    return build_measure


@pytest.fixture
def make_station() -> Callable[..., Station]:
    return build_station
