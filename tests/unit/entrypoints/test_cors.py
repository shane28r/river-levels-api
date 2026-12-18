import pytest
from fastapi.testclient import TestClient

from river_levels.views import ReadModelUnavailableError
from tests.unit.entrypoints.conftest import FailingReadModel, MakeClient

ALLOW_ORIGIN = "access-control-allow-origin"


def test_an_allowed_origin_is_allowed_on_a_200(api_client: TestClient, allowed_origin: str) -> None:
    response = api_client.get("/api/v1/stations", headers={"Origin": allowed_origin})

    assert response.status_code == 200
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


def test_an_allowed_origin_is_allowed_on_a_404(api_client: TestClient, allowed_origin: str) -> None:
    response = api_client.get("/api/v1/stations/NOPE", headers={"Origin": allowed_origin})

    assert response.status_code == 404
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


@pytest.mark.parametrize(
    ("error", "status"),
    [(ReadModelUnavailableError(), 503), (RuntimeError("boom"), 500)],
)
def test_an_allowed_origin_is_allowed_on_server_errors(
    make_client: MakeClient, allowed_origin: str, error: Exception, status: int
) -> None:
    client = make_client(FailingReadModel(error))

    response = client.get("/api/v1/stations", headers={"Origin": allowed_origin})

    assert response.status_code == status
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


def test_another_origin_is_not_allowed(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations", headers={"Origin": "http://elsewhere.test"})

    assert response.status_code == 200
    assert ALLOW_ORIGIN not in response.headers


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_a_preflight_for_a_read_succeeds(
    api_client: TestClient, allowed_origin: str, method: str
) -> None:
    response = api_client.options(
        "/api/v1/stations",
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "if-none-match",
        },
    )

    assert response.status_code == 200
    assert response.headers[ALLOW_ORIGIN] == allowed_origin
    assert method in response.headers["access-control-allow-methods"]


def test_the_etag_header_is_exposed_to_the_browser(
    api_client: TestClient, allowed_origin: str
) -> None:
    response = api_client.get("/api/v1/stations", headers={"Origin": allowed_origin})

    assert response.headers["access-control-expose-headers"] == "ETag"
