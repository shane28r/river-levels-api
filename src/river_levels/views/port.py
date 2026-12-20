"""The read model port: the station queries the API needs, independent of any database."""

import abc
from collections.abc import Sequence
from datetime import date, datetime

from river_levels.domain.model import DailyReading
from river_levels.views.dtos import SearchableStation, StationDetail, StationSummary


def check_date_range(start: date, end: date) -> None:
    """The checks every `daily_max_readings` makes before it looks anything up.

    Raises `ValueError` if `start` is after `end`, or if either is a `datetime`: the range is
    whole UTC days, and a time of day would be silently dropped.
    """
    for name, value in (("start", start), ("end", end)):
        if isinstance(value, datetime):
            raise ValueError(f"{name} must be a date, not a datetime: got {value!r}")
    if start > end:
        raise ValueError(f"start must not be after end: got start={start}, end={end}")


class ReadModelUnavailableError(Exception):
    """The read model's data store can't be reached right now. Retrying later may work.

    The message is fixed and generic: it never carries the host, user, password or driver text.
    It is not a `DomainError`: an unreachable database says nothing about stations.
    """

    def __init__(self) -> None:
        super().__init__("The station data store is unavailable")


class StationReadModel(abc.ABC):
    """Read-only queries over stations, their measures and their daily maxima."""

    @abc.abstractmethod
    def list_stations(self) -> Sequence[StationSummary]:
        """Every station, one per reference, ordered by reference.

        Raises `ReadModelUnavailableError` if the data store can't be reached.
        """

    @abc.abstractmethod
    def list_searchable_stations(self) -> Sequence[SearchableStation]:
        """What the search needs from every station, one per reference, ordered by reference.

        The same stations as `list_stations`: where two share a reference, the lowest id.
        Raises `ReadModelUnavailableError` if the data store can't be reached.
        """

    @abc.abstractmethod
    def get_station(self, reference: str) -> StationDetail:
        """The station with exactly this reference.

        Raises `StationNotFoundError` if there is none, and `ReadModelUnavailableError` if the
        data store can't be reached.
        """

    @abc.abstractmethod
    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> Sequence[DailyReading]:
        """The highest value of each measure on each UTC day from `start` to `end`, inclusive.

        With `measure_id` set, only that measure; with `None`, every measure of the station.
        Ordered by day, then measure id in plain string (code point) order, as Python sorts,
        whatever the database's collation. Days with no readings are absent.

        Raises `ValueError` for a bad range (see `check_date_range`), `StationNotFoundError` for
        an unknown reference, `MeasureNotFoundError` for a measure the station doesn't have,
        and `ReadModelUnavailableError` if the data store can't be reached.
        """
