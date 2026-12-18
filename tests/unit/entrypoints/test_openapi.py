from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app

PROBLEM_REF = {"$ref": "#/components/schemas/ProblemDetail"}


@pytest.fixture
def openapi(api_client: TestClient) -> dict[str, Any]:
    document: dict[str, Any] = api_client.get("/openapi.json").json()
    return document


def _responses(openapi: dict[str, Any], path: str) -> dict[str, Any]:
    responses: dict[str, Any] = openapi["paths"][path]["get"]["responses"]
    return responses


def test_both_station_paths_are_listed(openapi: dict[str, Any]) -> None:
    assert "/api/v1/stations" in openapi["paths"]
    assert "/api/v1/stations/{reference}" in openapi["paths"]


@pytest.mark.parametrize(
    ("path", "schema"),
    [
        ("/api/v1/stations", "StationListResponse"),
        ("/api/v1/stations/{reference}", "StationResponse"),
    ],
)
def test_the_200_response_documents_the_schema(
    openapi: dict[str, Any], path: str, schema: str
) -> None:
    content = _responses(openapi, path)["200"]["content"]

    assert content["application/json"]["schema"] == {"$ref": f"#/components/schemas/{schema}"}


@pytest.mark.parametrize(
    ("path", "codes"),
    [
        ("/api/v1/stations", ["500", "503"]),
        ("/api/v1/stations/{reference}", ["404", "422", "500", "503"]),
    ],
)
def test_error_responses_are_problem_details(
    openapi: dict[str, Any], path: str, codes: list[str]
) -> None:
    responses = _responses(openapi, path)

    for code in codes:
        assert responses[code]["content"] == {"application/problem+json": {"schema": PROBLEM_REF}}


@pytest.mark.parametrize("path", ["/api/v1/stations", "/api/v1/stations/{reference}"])
def test_caching_is_documented(openapi: dict[str, Any], path: str) -> None:
    responses = _responses(openapi, path)

    assert set(responses["200"]["headers"]) == {"ETag", "Cache-Control"}
    assert "content" not in responses["304"]
    assert "ETag" in responses["304"]["headers"]


@pytest.mark.parametrize("path", ["/api/v1/stations", "/api/v1/stations/{reference}"])
def test_head_is_left_out_of_the_document(openapi: dict[str, Any], path: str) -> None:
    assert list(openapi["paths"][path]) == ["get"]


def test_a_real_duplicate_operation_id_is_still_reported(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test-only/a", operation_id="same")
    def first() -> None:
        return None

    @app.get("/test-only/b", operation_id="same")
    def second() -> None:
        return None

    with pytest.warns(UserWarning, match="Duplicate Operation ID same"):
        app.openapi()


def test_the_problem_schema_is_a_component(openapi: dict[str, Any]) -> None:
    schemas = openapi["components"]["schemas"]
    problem = schemas["ProblemDetail"]

    assert set(problem["required"]) == {"title", "status", "detail", "instance"}
    assert problem["additionalProperties"] is True
    assert "HTTPValidationError" not in schemas


def test_examples_come_from_the_seed_data(openapi: dict[str, Any]) -> None:
    example = openapi["components"]["schemas"]["StationResponse"]["examples"][0]

    assert example["reference"] == "T1001"


def test_the_document_is_built_once(api_client: TestClient) -> None:
    app = api_client.app
    assert isinstance(app, FastAPI)
    first = app.openapi()

    assert app.openapi() is first
