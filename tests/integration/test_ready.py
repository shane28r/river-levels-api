from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app


def test_ready_is_200_against_the_test_database(test_settings: Settings) -> None:
    with TestClient(create_app(test_settings)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
