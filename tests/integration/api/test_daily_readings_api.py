"""The daily readings endpoint end to end: real lifespan, SqlStationReadModel, seeded database.

Every request gives explicit dates, so the result doesn't depend on today's date. The expected
bodies are written out by hand from ``seed.sql``, not built with the code under test.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import URL, create_engine, text

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from tests.integration.views.seed_data import DEC_1, DEC_3, FLOW_102, LEVEL_101

DAILY = "/api/v1/stations/T1001/readings/daily"
DEC = {"start": DEC_1.isoformat(), "end": DEC_3.isoformat()}

FLOW: dict[str, Any] = {
    "id": FLOW_102,
    "parameter": "flow",
    "qualifier": None,
    "unit": "m3/s",
    "readings": [{"date": "2026-12-01", "max_value": 12.5}],
}
LEVEL: dict[str, Any] = {
    "id": LEVEL_101,
    "parameter": "level",
    "qualifier": "Stage",
    "unit": "mASD",
    "readings": [
        {"date": "2026-12-01", "max_value": 0.9},
        {"date": "2026-12-02", "max_value": 0.4},
    ],
}


@pytest.fixture(scope="module")
def api_client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as client:
        yield client


def test_the_daily_maxima_match_the_seed_data(api_client: TestClient) -> None:
    response = api_client.get(DAILY, params=DEC)

    assert response.status_code == 200
    assert response.json() == {
        "reference": "T1001",
        "start": "2026-12-01",
        "end": "2026-12-03",
        "measures": [FLOW, LEVEL],
    }


def test_one_measure_matches_the_seed_data(api_client: TestClient) -> None:
    response = api_client.get(DAILY, params={**DEC, "measure": LEVEL_101})

    assert response.status_code == 200
    assert response.json()["measures"] == [LEVEL]


def test_an_unknown_measure_is_a_404_problem(api_client: TestClient) -> None:
    response = api_client.get(DAILY, params={**DEC, "measure": "NOPE"})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "/problems/measure-not-found"


@pytest.mark.parametrize(
    "path", ["/api/v1/stations/T1001%00", "/api/v1/stations/T1001%00/readings/daily"]
)
def test_a_nul_byte_in_the_reference_is_a_404_problem(api_client: TestClient, path: str) -> None:
    response = api_client.get(path, params=DEC if path.endswith("daily") else None)

    assert response.status_code == 404
    assert response.json()["type"] == "/problems/station-not-found"


def test_without_the_table_only_the_daily_readings_fail(
    own_database_url: URL, caplog: pytest.LogCaptureFixture
) -> None:
    """An error, not an empty graph: an empty one would look like a station with no readings."""
    settings = Settings(
        environment="test",
        database_url=SecretStr(own_database_url.render_as_string(hide_password=False)),
    )
    engine = create_engine(own_database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE public.daily_maximum"))
    engine.dispose()

    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        daily = client.get(DAILY, params=DEC)
        others = [
            client.get(path).status_code
            for path in (
                "/api/v1/stations",
                "/api/v1/stations/T1001",
                "/api/v1/search/stations?q=wye",
            )
        ]

    assert daily.status_code == 500
    assert daily.headers["content-type"] == "application/problem+json"
    assert "daily_maximum" not in daily.text
    assert 'relation "public.daily_maximum" does not exist' in caplog.text
    assert others == [200, 200, 200]
