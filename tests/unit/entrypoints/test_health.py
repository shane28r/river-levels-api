import pytest
from fastapi.testclient import TestClient

import river_levels
from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app


def test_health_reports_ok_with_version_and_environment(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": river_levels.__version__,
        "environment": "test",
    }


@pytest.mark.parametrize(
    ("build_version", "expected"),
    [("1.4.0-42", "1.4.0-42"), (None, river_levels.__version__), ("", river_levels.__version__)],
)
def test_health_and_openapi_report_the_same_version(
    settings: Settings, build_version: str | None, expected: str
) -> None:
    # Through the constructor, so that an empty value is validated as it is from the environment.
    built = Settings(
        _env_file=None,
        environment="test",
        database_url=settings.database_url,
        build_version=build_version,
    )
    with TestClient(create_app(built)) as client:
        assert client.get("/health").json()["version"] == expected
        assert client.get("/openapi.json").json()["info"]["version"] == expected


def test_openapi_documents_health_with_its_schema(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    response_schema = schema["paths"]["/health"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert response_schema == {"$ref": "#/components/schemas/HealthResponse"}
    assert "HealthResponse" in schema["components"]["schemas"]


def test_docs_page_is_served(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200


def test_cors_allows_configured_origin(client: TestClient, allowed_origin: str) -> None:
    response = client.get("/health", headers={"Origin": allowed_origin})

    assert response.headers["access-control-allow-origin"] == allowed_origin


def test_cors_ignores_unknown_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "http://evil.test"})

    assert "access-control-allow-origin" not in response.headers
