from river_levels.domain.model import LevelStatus


def test_level_status_has_exactly_four_members() -> None:
    assert [status.name for status in LevelStatus] == ["LOW", "NORMAL", "HIGH", "UNKNOWN"]


def test_level_status_serialises_to_stable_lowercase_strings() -> None:
    assert [str(status) for status in LevelStatus] == ["low", "normal", "high", "unknown"]
    assert LevelStatus("high") is LevelStatus.HIGH
