"""API fixtures: the real app with the read model replaced by the fake or a failing stub.

Every app here also has "now" fixed at ``NOW`` and "today" at ``TODAY``, so default date
ranges are predictable.
"""

from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.domain.model import DailyReading
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.dependencies import (
    get_now,
    get_station_read_model,
    get_station_search,
    get_today,
)
from river_levels.views import (
    CachedSearchIndex,
    SearchableStation,
    StationDetail,
    StationReadModel,
    StationSummary,
)
from tests.fakes import FakeStationReadModel
from tests.integration.views.seed_data import DAILY_MAXIMA, STATIONS

TODAY = date(2026, 12, 18)
"""The UTC date every test app treats as today."""
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
"""The time every test app treats as now: midday on ``TODAY``."""

MakeClient = Callable[[StationReadModel], TestClient]
"""Builds a client whose app uses the given read model."""


class FailingReadModel(StationReadModel):
    """A read model that raises the given exception from every method."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def list_stations(self) -> Sequence[StationSummary]:
        raise self.error

    def list_searchable_stations(self) -> Sequence[SearchableStation]:
        raise self.error

    def get_station(self, reference: str) -> StationDetail:
        raise self.error

    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> Sequence[DailyReading]:
        raise self.error


class CountingReadModel(StationReadModel):
    """Wraps a read model and counts the calls made to it, and the references asked for."""

    def __init__(self, inner: StationReadModel) -> None:
        self.inner = inner
        self.list_calls = 0
        self.searchable_calls = 0
        self.references: list[str] = []
        self.daily_calls: list[tuple[str, str | None, date, date]] = []

    @property
    def calls(self) -> int:
        """Every call made, of any kind."""
        return (
            self.list_calls + self.searchable_calls + len(self.references) + len(self.daily_calls)
        )

    def list_stations(self) -> Sequence[StationSummary]:
        self.list_calls += 1
        return self.inner.list_stations()

    def list_searchable_stations(self) -> Sequence[SearchableStation]:
        self.searchable_calls += 1
        return self.inner.list_searchable_stations()

    def get_station(self, reference: str) -> StationDetail:
        self.references.append(reference)
        return self.inner.get_station(reference)

    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> Sequence[DailyReading]:
        self.daily_calls.append((reference, measure_id, start, end))
        return self.inner.daily_max_readings(reference, measure_id, start, end)


def use_read_model(app: FastAPI, read_model: StationReadModel) -> None:
    """Make every route of ``app`` use ``read_model``, with now fixed at ``NOW``.

    The search gets its own cache over ``read_model``, with the app's time to live, as the
    lifespan would build it.
    """
    settings: Settings = app.state.settings
    search = CachedSearchIndex(read_model, ttl_seconds=settings.search_index_ttl_seconds)
    app.dependency_overrides[get_station_read_model] = lambda: read_model
    app.dependency_overrides[get_station_search] = lambda: search
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_today] = lambda: TODAY


@pytest.fixture
def fake_read_model() -> CountingReadModel:
    """The seed stations and their daily maxima, in a fake that counts its calls."""
    return CountingReadModel(FakeStationReadModel(stations=STATIONS, readings=DAILY_MAXIMA))


@pytest.fixture
def api_app(settings: Settings, fake_read_model: CountingReadModel) -> FastAPI:
    app = create_app(settings)
    use_read_model(app, fake_read_model)
    return app


@pytest.fixture
def api_client(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app) as test_client:
        yield test_client


@pytest.fixture
def make_client(settings: Settings) -> Iterator[MakeClient]:
    """Build clients whose app uses a given read model. Closed at the end of the test."""
    clients: list[TestClient] = []

    def make(read_model: StationReadModel) -> TestClient:
        app = create_app(settings)
        use_read_model(app, read_model)
        test_client = TestClient(app)
        test_client.__enter__()
        clients.append(test_client)
        return test_client

    yield make
    for test_client in clients:
        test_client.__exit__(None, None, None)
