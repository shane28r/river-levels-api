from datetime import date, datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from river_levels.views import SqlStationReadModel


class _FailingFactory(sessionmaker[Session]):
    """A session factory that fails the test if anything opens a session."""

    def __call__(self, **local_kw: object) -> Session:
        pytest.fail("the read model opened a session")


def test_start_after_end_raises_before_opening_a_session() -> None:
    read_model = SqlStationReadModel(_FailingFactory())

    with pytest.raises(ValueError, match="start must not be after end"):
        read_model.daily_max_readings("T1001", None, date(2026, 12, 2), date(2026, 12, 1))


def test_a_datetime_raises_before_opening_a_session() -> None:
    read_model = SqlStationReadModel(_FailingFactory())

    with pytest.raises(ValueError, match="start must be a date, not a datetime"):
        read_model.daily_max_readings("T1001", None, datetime(2026, 12, 1, 23), date(2026, 12, 2))
