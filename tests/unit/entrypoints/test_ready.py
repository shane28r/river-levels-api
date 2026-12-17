import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from river_levels.adapters.database import DatabaseCheck
from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.routes.health import get_database_check
from tests.helpers import SENSITIVE


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


def _override_check(app: FastAPI, *, result: bool) -> None:
    def fake_check() -> DatabaseCheck:
        return lambda: result

    app.dependency_overrides[get_database_check] = fake_check


def test_ready_is_200_when_the_database_answers(app: FastAPI) -> None:
    _override_check(app, result=True)

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}


def test_ready_is_503_when_the_database_is_unavailable(app: FastAPI) -> None:
    _override_check(app, result=False)

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}


def test_health_stays_200_when_the_database_is_unavailable(app: FastAPI) -> None:
    _override_check(app, result=False)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


# The shared client's database URL points at a local port with nothing listening.


def test_ready_uses_the_real_check_and_hides_driver_details(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}
    assert "127.0.0.1" not in response.text
    assert SENSITIVE not in response.text


def test_app_starts_and_health_answers_with_the_database_down(client: TestClient) -> None:
    assert client.get("/health").status_code == 200


def test_lifespan_exposes_only_read_only_database_access(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    bind = app.state.session_factory.kw["bind"]
    assert bind.get_execution_options()["postgresql_readonly"] is True
    assert callable(app.state.database_check)
    # The writable engine stays inside the lifespan, out of reach of routes.
    assert not hasattr(app.state, "engine")


def test_openapi_documents_both_readiness_responses(client: TestClient) -> None:
    responses = client.get("/openapi.json").json()["paths"]["/health/ready"]["get"]["responses"]

    for code in ("200", "503"):
        schema = responses[code]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ReadinessResponse"}
