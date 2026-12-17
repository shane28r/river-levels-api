import pickle
import re

import pytest

from river_levels.domain.exceptions import (
    DomainError,
    InvalidDomainValueError,
    MeasureNotFoundError,
    StationNotFoundError,
)


@pytest.mark.parametrize(
    "error_type", [InvalidDomainValueError, StationNotFoundError, MeasureNotFoundError]
)
def test_every_domain_exception_is_a_domain_error(error_type: type[Exception]) -> None:
    assert issubclass(error_type, DomainError)


def test_invalid_domain_value_is_also_a_value_error() -> None:
    assert issubclass(InvalidDomainValueError, ValueError)


def test_station_not_found_carries_the_reference() -> None:
    error = StationNotFoundError("E24805")

    assert error.reference == "E24805"
    assert str(error) == "No station with reference 'E24805'"


def test_measure_not_found_carries_station_and_measure() -> None:
    error = MeasureNotFoundError("E24805", "E24805-flow--i-15_min-m3_s")

    assert error.station_reference == "E24805"
    assert error.measure_id == "E24805-flow--i-15_min-m3_s"
    assert str(error) == "Station 'E24805' has no measure 'E24805-flow--i-15_min-m3_s'"


@pytest.mark.parametrize(
    "error",
    [
        StationNotFoundError("E24805"),
        MeasureNotFoundError("E24805", "m1"),
        InvalidDomainValueError("bad"),
    ],
)
def test_messages_contain_no_http_or_framework_terms(error: DomainError) -> None:
    message = str(error).lower()

    assert not re.search(r"\b[1-5]\d\d\b", message)
    for term in ("http", "status", "fastapi", "pydantic", "sqlalchemy", "request", "response"):
        assert term not in message


@pytest.mark.parametrize(
    "error", [StationNotFoundError("E24805"), MeasureNotFoundError("E24805", "m1")]
)
def test_not_found_errors_survive_pickling(error: DomainError) -> None:
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301 - round-trips our own object

    assert type(restored) is type(error)
    assert str(restored) == str(error)
    assert vars(restored) == vars(error)
