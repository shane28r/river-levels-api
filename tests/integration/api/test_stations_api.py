"""The stations API end to end: real lifespan, SqlStationReadModel and the seeded database."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.schemas import StationListResponse, StationResponse
from tests.integration.views.seed_data import STATIONS, T1001


@pytest.fixture(scope="module")
def api_client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as client:
        yield client


def test_the_list_matches_the_seed_data(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations")

    assert response.status_code == 200
    expected = StationListResponse.from_dtos([station.summary() for station in STATIONS])
    assert response.json() == expected.model_dump(mode="json")


def test_a_station_matches_the_seed_data(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/T1001")

    assert response.status_code == 200
    assert response.json() == StationResponse.from_dto(T1001).model_dump(mode="json")


def test_an_unknown_station_is_a_404_problem(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/NOPE")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "/problems/station-not-found"
