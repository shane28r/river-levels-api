"""In-memory fakes of the ports, for tests that shouldn't need PostgreSQL."""

from collections.abc import Iterable
from datetime import date

from river_levels.domain.exceptions import MeasureNotFoundError, StationNotFoundError
from river_levels.domain.model import DailyReading
from river_levels.views import (
    SearchableStation,
    StationDetail,
    StationReadModel,
    StationSummary,
)
from river_levels.views.port import check_date_range


class FakeStationReadModel(StationReadModel):
    """A read model over DTOs and precomputed daily maxima.

    It models the result after duplicate references are resolved, so two stations with one
    reference are rejected, and the result of the daily `max()`, so two maxima for one measure
    on one day are rejected too. Raw readings, NaN and time zones are SQL concerns, covered by the
    integration tests.
    """

    def __init__(
        self,
        stations: Iterable[StationDetail] = (),
        readings: Iterable[DailyReading] = (),
    ) -> None:
        self._stations: dict[str, StationDetail] = {}
        for station in stations:
            if station.reference in self._stations:
                raise ValueError(f"More than one station with reference {station.reference!r}")
            self._stations[station.reference] = station
        self._readings = tuple(readings)
        days: set[tuple[date, str]] = set()
        for reading in self._readings:
            key = (reading.day, reading.measure_id)
            if key in days:
                raise ValueError(
                    f"More than one daily maximum for measure {reading.measure_id!r} "
                    f"on {reading.day}"
                )
            days.add(key)

    def list_stations(self) -> list[StationSummary]:
        return [self._stations[reference].summary() for reference in sorted(self._stations)]

    def list_searchable_stations(self) -> list[SearchableStation]:
        return [self._stations[reference].searchable() for reference in sorted(self._stations)]

    def get_station(self, reference: str) -> StationDetail:
        try:
            return self._stations[reference]
        except KeyError:
            raise StationNotFoundError(reference) from None

    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> list[DailyReading]:
        check_date_range(start, end)
        station = self.get_station(reference)
        measure_ids = {measure.id for measure in station.measures}
        if measure_id is not None:
            if measure_id not in measure_ids:
                raise MeasureNotFoundError(reference, measure_id)
            measure_ids = {measure_id}
        return sorted(
            reading
            for reading in self._readings
            if reading.measure_id in measure_ids and start <= reading.day <= end
        )
