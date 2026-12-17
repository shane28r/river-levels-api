import operator
from collections.abc import Callable

import pytest

from river_levels.domain.model import LevelStatus


def test_level_status_has_exactly_four_members() -> None:
    assert [status.name for status in LevelStatus] == ["LOW", "NORMAL", "HIGH", "UNKNOWN"]


def test_level_status_serialises_to_stable_lowercase_strings() -> None:
    assert [str(status) for status in LevelStatus] == ["low", "normal", "high", "unknown"]
    assert LevelStatus("high") is LevelStatus.HIGH


@pytest.mark.parametrize("op", [operator.lt, operator.le, operator.gt, operator.ge])
def test_level_statuses_cannot_be_ordered(op: Callable[[object, object], bool]) -> None:
    with pytest.raises(TypeError):
        op(LevelStatus.HIGH, LevelStatus.LOW)
