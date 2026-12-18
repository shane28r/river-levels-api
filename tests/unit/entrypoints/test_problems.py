import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.domain.exceptions import (
    InvalidDomainValueError,
    MeasureNotFoundError,
    StationNotFoundError,
)
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.problems import (
    DOMAIN_PROBLEMS,
    MEASURE_NOT_FOUND,
    STATION_NOT_FOUND,
)
from river_levels.views import ReadModelUnavailableError
from tests.helpers import SENSITIVE
from tests.unit.entrypoints.conftest import FailingReadModel, MakeClient

PROBLEM = "application/problem+json"


def _assert_problem(response_json: dict[str, object], **expected: object) -> None:
    for key, value in expected.items():
        assert response_json[key] == value, key
    assert {"type", "title", "status", "detail", "instance"} <= set(response_json)


def test_an_unknown_path_under_the_api_is_a_404_problem(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
        "instance": "/api/v1/nope",
    }


def test_an_unknown_path_outside_the_api_is_a_problem_too(api_client: TestClient) -> None:
    response = api_client.get("/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM


def test_a_wrong_method_is_a_405_problem(api_client: TestClient) -> None:
    response = api_client.post("/api/v1/stations")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM
    # Starlette lists the route's methods in set order.
    assert set(response.headers["allow"].split(", ")) == {"GET", "HEAD"}
    _assert_problem(
        response.json(),
        type="about:blank",
        title="Method Not Allowed",
        status=405,
        detail="Method Not Allowed",
        instance="/api/v1/stations",
    )


def test_a_validation_error_is_a_422_problem_without_the_input(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test-only/{number}")
    def echo(number: int) -> int:
        return number

    with TestClient(app) as client:
        response = client.get(f"/test-only/not-a-number-{SENSITIVE}")

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    _assert_problem(
        body,
        type="/problems/validation-error",
        title="Request validation failed",
        status=422,
        detail="The request has 1 invalid value",
        instance=f"/test-only/not-a-number-{SENSITIVE}",
    )
    assert body["errors"] == [
        {
            "loc": ["path", "number"],
            "msg": "Input should be a valid integer, unable to parse string as an integer",
            "type": "int_parsing",
        }
    ]


def test_a_validation_error_counts_every_invalid_value(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test-only/{first}/{second}")
    def pair(first: int, second: int) -> int:
        return first + second

    with TestClient(app) as client:
        body = client.get("/test-only/a/b").json()

    assert body["detail"] == "The request has 2 invalid values"
    assert [error["loc"] for error in body["errors"]] == [["path", "first"], ["path", "second"]]


def test_an_unreachable_database_is_a_503_problem(make_client: MakeClient) -> None:
    client = make_client(FailingReadModel(ReadModelUnavailableError()))

    response = client.get("/api/v1/stations/T1001")

    assert response.status_code == 503
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["retry-after"] == "30"
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "type": "/problems/service-unavailable",
        "title": "Service unavailable",
        "status": 503,
        "detail": "Station data is temporarily unavailable. Try again later.",
        "instance": "/api/v1/stations/T1001",
    }


def test_an_unexpected_error_is_a_logged_500_problem(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(FailingReadModel(RuntimeError(f"secret detail {SENSITIVE}")))

    response = client.get("/api/v1/stations")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "An unexpected error occurred.",
        "instance": "/api/v1/stations",
    }
    assert SENSITIVE not in response.text
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    exc_info = errors[0].exc_info
    assert isinstance(exc_info, tuple)
    assert isinstance(exc_info[1], RuntimeError)


def test_an_unmapped_domain_error_is_a_logged_500_problem(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(FailingReadModel(InvalidDomainValueError("bad row")))

    response = client.get("/api/v1/stations/T1001")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["detail"] == "An unexpected error occurred."
    assert "bad row" not in response.text
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    exc_info = errors[0].exc_info
    assert isinstance(exc_info, tuple)
    assert isinstance(exc_info[1], InvalidDomainValueError)


def test_a_subclass_of_a_mapped_domain_error_maps_like_its_parent(
    make_client: MakeClient,
) -> None:
    class RetiredStationError(StationNotFoundError):
        pass

    assert RetiredStationError not in DOMAIN_PROBLEMS
    client = make_client(FailingReadModel(RetiredStationError("OLD1")))

    response = client.get("/api/v1/stations/OLD1")

    assert response.status_code == 404
    assert response.json()["type"] == STATION_NOT_FOUND.type


def test_instance_leaves_out_the_query_string(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/NOPE?x=1")

    assert response.json()["instance"] == "/api/v1/stations/NOPE"


@pytest.mark.parametrize(
    ("path", "instance"),
    [
        ("/api/v1/stations/A%20B", "/api/v1/stations/A%20B"),
        ("/api/v1/stations/a%0Ab", "/api/v1/stations/a%0Ab"),
        ("/api/v1/nope%22", "/api/v1/nope%22"),
    ],
)
def test_instance_is_a_valid_uri_reference(
    api_client: TestClient, path: str, instance: str
) -> None:
    response = api_client.get(path)

    assert response.status_code == 404
    assert response.json()["instance"] == instance


def test_logged_paths_cannot_forge_log_lines(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(FailingReadModel(RuntimeError("boom")))

    client.get("/api/v1/stations/T1001%0AINFO%20forged")

    [record] = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert record.getMessage() == "Unhandled error on GET /api/v1/stations/T1001%0AINFO%20forged"


def test_a_trailing_slash_is_a_404_problem_not_a_redirect(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/", follow_redirects=False)

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert "location" not in response.headers


def test_a_non_standard_status_keeps_its_code(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test-only/teapot")
    def teapot() -> None:
        raise HTTPException(status_code=499, detail="Client went away")

    with TestClient(app) as client:
        response = client.get("/test-only/teapot")

    assert response.status_code == 499
    assert response.headers["content-type"] == PROBLEM
    _assert_problem(response.json(), title="Error", status=499, detail="Client went away")


def test_health_ready_keeps_its_own_503_body(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}


# The shared client has no override: the real SqlStationReadModel meets a closed port.


def test_the_real_read_model_turns_a_refused_connection_into_a_503(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = client.get("/api/v1/stations")

    assert response.status_code == 503
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["type"] == "/problems/service-unavailable"
    assert "127.0.0.1" not in response.text
    assert SENSITIVE not in response.text
    assert all(SENSITIVE not in record.getMessage() for record in caplog.records)


def test_the_lifespan_builds_one_read_model_for_the_app(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    first = app.state.station_read_model
    client.get("/api/v1/stations")

    assert app.state.station_read_model is first


def test_an_error_after_the_response_started_is_reraised(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test-only/stream")
    def stream() -> StreamingResponse:
        def chunks() -> Iterator[bytes]:
            yield b"partial"
            raise RuntimeError("broke mid-stream")

        return StreamingResponse(chunks())

    with TestClient(app) as client, pytest.raises(RuntimeError, match="broke mid-stream"):
        client.get("/test-only/stream")


def test_measure_not_found_is_a_404_problem_type() -> None:
    assert DOMAIN_PROBLEMS[MeasureNotFoundError] is MEASURE_NOT_FOUND
    assert MEASURE_NOT_FOUND.type == "/problems/measure-not-found"
    assert MEASURE_NOT_FOUND.title == "Measure not found"
    assert MEASURE_NOT_FOUND.status == 404


def test_a_measure_not_found_error_is_a_404_problem(make_client: MakeClient) -> None:
    client = make_client(FailingReadModel(MeasureNotFoundError("T1001", "NOPE")))

    response = client.get("/api/v1/stations/T1001/readings/daily?measure=NOPE")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["cache-control"] == "no-store"
    _assert_problem(
        response.json(),
        type="/problems/measure-not-found",
        title="Measure not found",
        status=404,
        detail="Station 'T1001' has no measure 'NOPE'",
        instance="/api/v1/stations/T1001/readings/daily",
    )
