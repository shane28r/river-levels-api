from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from tests.integration.views.seed_data import FLOW_102, LEVEL_101

PROBLEM_REF = {"$ref": "#/components/schemas/ProblemDetail"}


@pytest.fixture
def openapi(api_client: TestClient) -> dict[str, Any]:
    document: dict[str, Any] = api_client.get("/openapi.json").json()
    return document


def _responses(openapi: dict[str, Any], path: str) -> dict[str, Any]:
    responses: dict[str, Any] = openapi["paths"][path]["get"]["responses"]
    return responses


DAILY = "/api/v1/stations/{reference}/readings/daily"
PATHS = ["/api/v1/stations", "/api/v1/stations/{reference}", DAILY]


def test_every_station_path_is_listed(openapi: dict[str, Any]) -> None:
    for path in PATHS:
        assert path in openapi["paths"]


@pytest.mark.parametrize(
    ("path", "schema"),
    [
        ("/api/v1/stations", "StationListResponse"),
        ("/api/v1/stations/{reference}", "StationResponse"),
        (DAILY, "DailyReadingsResponse"),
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
        (DAILY, ["404", "422", "500", "503"]),
    ],
)
def test_error_responses_are_problem_details(
    openapi: dict[str, Any], path: str, codes: list[str]
) -> None:
    responses = _responses(openapi, path)

    for code in codes:
        assert responses[code]["content"] == {"application/problem+json": {"schema": PROBLEM_REF}}


@pytest.mark.parametrize("path", PATHS)
def test_caching_is_documented(openapi: dict[str, Any], path: str) -> None:
    responses = _responses(openapi, path)

    assert set(responses["200"]["headers"]) == {"ETag", "Cache-Control"}
    assert "content" not in responses["304"]
    assert "ETag" in responses["304"]["headers"]


@pytest.mark.parametrize("path", PATHS)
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


def test_the_daily_readings_responses_are_documented(openapi: dict[str, Any]) -> None:
    assert set(_responses(openapi, DAILY)) == {"200", "304", "404", "422", "500", "503"}


def test_the_daily_readings_query_parameters_are_documented(openapi: dict[str, Any]) -> None:
    parameters = {
        parameter["name"]: parameter
        for parameter in openapi["paths"][DAILY]["get"]["parameters"]
        if parameter["in"] == "query"
    }

    assert set(parameters) == {"start", "end", "measure"}
    for parameter in parameters.values():
        assert parameter["required"] is False
    assert "YYYY-MM-DD" in parameters["start"]["description"]
    assert "365 days" in parameters["start"]["description"]
    assert "1827" in parameters["end"]["description"]
    assert "today" in parameters["end"]["description"]
    measure_schema = parameters["measure"]["schema"]["anyOf"][0]
    assert measure_schema == {"type": "string", "maxLength": 255}


def test_the_daily_readings_example_uses_the_seed_data(openapi: dict[str, Any]) -> None:
    example = openapi["components"]["schemas"]["DailyReadingsResponse"]["examples"][0]

    assert example["reference"] == "T1001"
    assert [measure["id"] for measure in example["measures"]] == [FLOW_102, LEVEL_101]


# Search

SEARCH = "/api/v1/search/stations"


def test_the_search_path_is_documented(openapi: dict[str, Any]) -> None:
    operations = openapi["paths"][SEARCH]
    responses = operations["get"]["responses"]

    assert list(operations) == ["get"]  # no HEAD
    assert operations["get"]["tags"] == ["search"]
    assert set(responses) == {"200", "304", "422", "500", "503"}
    assert responses["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/StationSearchResponse"
    }
    assert set(responses["200"]["headers"]) == {"ETag", "Cache-Control"}
    assert "content" not in responses["304"]
    for code in ("422", "500", "503"):
        assert responses[code]["content"] == {"application/problem+json": {"schema": PROBLEM_REF}}


def test_the_search_query_parameters_are_documented(openapi: dict[str, Any]) -> None:
    parameters = {
        parameter["name"]: parameter
        for parameter in openapi["paths"][SEARCH]["get"]["parameters"]
        if parameter["in"] == "query"
    }

    assert set(parameters) == {"q", "limit"}
    assert parameters["q"]["required"] is True
    assert parameters["q"]["schema"]["minLength"] == 2
    assert parameters["q"]["schema"]["maxLength"] == 100
    assert "control characters" in parameters["q"]["description"]
    assert parameters["limit"]["required"] is False
    assert parameters["limit"]["schema"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 25,
        "title": "Limit",
    }
    assert "Defaults to 10" in parameters["limit"]["description"]


def test_the_search_example_uses_the_seed_data(openapi: dict[str, Any]) -> None:
    example = openapi["components"]["schemas"]["StationSearchResponse"]["examples"][0]

    assert example["total"] == 2
    assert [result["reference"] for result in example["results"]] == ["T1009", "T1007"]
