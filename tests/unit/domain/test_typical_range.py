import dataclasses
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import LevelStatus, TypicalRange

NON_FINITE = [math.nan, math.inf, -math.inf]
RANK = {LevelStatus.LOW: 0, LevelStatus.NORMAL: 1, LevelStatus.HIGH: 2}

finite_floats = st.floats(allow_nan=False, allow_infinity=False)
bounded_floats = st.floats(min_value=-1e6, max_value=1e6)


@st.composite
def typical_ranges(draw: st.DrawFn) -> TypicalRange:
    low = draw(bounded_floats)
    gap = draw(st.floats(min_value=1e-3, max_value=1e6))
    return TypicalRange(low=low, high=low + gap)


# Construction


@pytest.mark.parametrize(
    ("low", "high"),
    [(2.0, 4.0), (0.0, 1.0), (-1.0, 0.0), (-3.5, -1.25), (-0.5, 0.5)],
)
def test_accepts_low_below_high_including_zero_and_negative(low: float, high: float) -> None:
    typical_range = TypicalRange(low=low, high=high)

    assert (typical_range.low, typical_range.high) == (low, high)


@pytest.mark.parametrize(("low", "high"), [(2.0, 2.0), (4.0, 2.0), (-1.0, -1.0)])
def test_rejects_low_not_below_high_and_states_both_values(low: float, high: float) -> None:
    with pytest.raises(InvalidDomainValueError) as excinfo:
        TypicalRange(low=low, high=high)

    assert f"low={low!r}" in str(excinfo.value)
    assert f"high={high!r}" in str(excinfo.value)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_rejects_non_finite_low(bad: float) -> None:
    with pytest.raises(InvalidDomainValueError, match=r"TypicalRange\.low must be a finite number"):
        TypicalRange(low=bad, high=1.0)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_rejects_non_finite_high(bad: float) -> None:
    with pytest.raises(
        InvalidDomainValueError, match=r"TypicalRange\.high must be a finite number"
    ):
        TypicalRange(low=1.0, high=bad)


def test_is_immutable() -> None:
    typical_range = TypicalRange(low=2.0, high=4.0)

    with pytest.raises(dataclasses.FrozenInstanceError):
        typical_range.low = 1.0  # type: ignore[misc]


def test_equal_ranges_are_equal_and_hash_the_same() -> None:
    first, second = TypicalRange(low=2.0, high=4.0), TypicalRange(low=2.0, high=4.0)

    assert first == second
    assert hash(first) == hash(second)
    assert first != TypicalRange(low=2.0, high=4.5)


# Classification


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.999, LevelStatus.LOW),
        (-10.0, LevelStatus.LOW),
        (2.0, LevelStatus.NORMAL),
        (3.0, LevelStatus.NORMAL),
        (4.0, LevelStatus.NORMAL),
        (4.001, LevelStatus.HIGH),
        (100.0, LevelStatus.HIGH),
    ],
)
def test_classify_uses_an_inclusive_normal_band(value: float, expected: LevelStatus) -> None:
    assert TypicalRange(low=2.0, high=4.0).classify(value) is expected


@pytest.mark.parametrize("bad", NON_FINITE)
def test_classify_rejects_non_finite_values(bad: float) -> None:
    with pytest.raises(InvalidDomainValueError, match="must be a finite number"):
        TypicalRange(low=2.0, high=4.0).classify(bad)


# Properties


@given(typical_ranges(), bounded_floats, bounded_floats)
def test_classify_is_monotonic(typical_range: TypicalRange, a: float, b: float) -> None:
    low_value, high_value = sorted((a, b))

    assert RANK[typical_range.classify(low_value)] <= RANK[typical_range.classify(high_value)]


@given(typical_ranges(), bounded_floats)
def test_classify_agrees_with_the_boundaries(typical_range: TypicalRange, value: float) -> None:
    status = typical_range.classify(value)

    assert (status is LevelStatus.LOW) == (value < typical_range.low)
    assert (status is LevelStatus.HIGH) == (value > typical_range.high)
    assert (status is LevelStatus.NORMAL) == (typical_range.low <= value <= typical_range.high)


@given(finite_floats, finite_floats)
def test_builds_exactly_when_low_is_below_high(low: float, high: float) -> None:
    if low < high:
        assert TypicalRange(low=low, high=high).low == low
    else:
        with pytest.raises(InvalidDomainValueError):
            TypicalRange(low=low, high=high)


def test_fields_are_keyword_only() -> None:
    with pytest.raises(TypeError):
        TypicalRange(2.0, 4.0)  # type: ignore[call-arg]
