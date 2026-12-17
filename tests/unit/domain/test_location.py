import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import Location

NON_FINITE = [math.nan, math.inf, -math.inf]


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [(52.192643, -0.064443), (90.0, 0.0), (-90.0, 0.0), (0.0, 180.0), (0.0, -180.0), (0.0, 0.0)],
)
def test_accepts_coordinates_within_bounds_including_boundaries(
    latitude: float, longitude: float
) -> None:
    location = Location(latitude=latitude, longitude=longitude)

    assert (location.latitude, location.longitude) == (latitude, longitude)


@pytest.mark.parametrize("latitude", [90.000001, -90.000001, 180.0])
def test_rejects_latitude_out_of_range(latitude: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="latitude must be between -90 and 90"):
        Location(latitude=latitude, longitude=0.0)


@pytest.mark.parametrize("longitude", [180.000001, -180.000001, 360.0])
def test_rejects_longitude_out_of_range(longitude: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="longitude must be between -180 and 180"):
        Location(latitude=0.0, longitude=longitude)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_rejects_non_finite_latitude(bad: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="latitude must be a finite number"):
        Location(latitude=bad, longitude=0.0)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_rejects_non_finite_longitude(bad: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="longitude must be a finite number"):
        Location(latitude=0.0, longitude=bad)


def test_same_coordinates_are_equal() -> None:
    assert Location(latitude=52.1, longitude=-0.06) == Location(latitude=52.1, longitude=-0.06)
    assert Location(latitude=52.1, longitude=-0.06) != Location(latitude=52.1, longitude=-0.07)


# Properties

latitudes = st.floats(min_value=-90.0, max_value=90.0)
longitudes = st.floats(min_value=-180.0, max_value=180.0)
outside_latitudes = st.floats(min_value=90.0, exclude_min=True, allow_infinity=False) | st.floats(
    max_value=-90.0, exclude_max=True, allow_infinity=False
)
outside_longitudes = st.floats(min_value=180.0, exclude_min=True, allow_infinity=False) | st.floats(
    max_value=-180.0, exclude_max=True, allow_infinity=False
)


@given(latitudes, longitudes)
def test_any_location_inside_the_bounds_builds(latitude: float, longitude: float) -> None:
    assert Location(latitude=latitude, longitude=longitude).latitude == latitude


@given(outside_latitudes, longitudes)
def test_any_latitude_outside_the_bounds_raises(latitude: float, longitude: float) -> None:
    with pytest.raises(InvalidDomainValueError):
        Location(latitude=latitude, longitude=longitude)


@given(latitudes, outside_longitudes)
def test_any_longitude_outside_the_bounds_raises(latitude: float, longitude: float) -> None:
    with pytest.raises(InvalidDomainValueError):
        Location(latitude=latitude, longitude=longitude)


def test_fields_are_keyword_only() -> None:
    with pytest.raises(TypeError):
        Location(52.1, -0.06)  # type: ignore[call-arg]
