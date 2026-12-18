"""HEAD answers like GET, without the body (RFC 9110 section 9.3.2)."""

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from river_levels.views import ReadModelUnavailableError
from tests.unit.entrypoints.conftest import CountingReadModel, FailingReadModel, MakeClient

# Headers that differ between any two responses, whatever the method.
_PER_RESPONSE = {"date"}


def _headers(response: Response) -> dict[str, str]:
    return {key: value for key, value in response.headers.items() if key not in _PER_RESPONSE}


@pytest.mark.parametrize(
    "path", ["/api/v1/stations", "/api/v1/stations/T1001", "/api/v1/stations/NOPE"]
)
def test_head_has_the_status_and_headers_of_get_and_no_body(
    api_client: TestClient, path: str
) -> None:
    get = api_client.get(path)
    head = api_client.head(path)

    assert head.status_code == get.status_code
    assert _headers(head) == _headers(get)
    assert head.content == b""


def test_head_with_a_matching_etag_is_a_304(api_client: TestClient) -> None:
    etag = api_client.get("/api/v1/stations").headers["etag"]

    response = api_client.head("/api/v1/stations", headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.headers["etag"] == etag


def test_head_with_the_database_down_is_a_503(make_client: MakeClient) -> None:
    client = make_client(FailingReadModel(ReadModelUnavailableError()))

    response = client.head("/api/v1/stations")

    assert response.status_code == 503
    assert response.headers["retry-after"] == "30"
    assert response.content == b""


def test_head_reads_the_data_once(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    api_client.head("/api/v1/stations")

    assert fake_read_model.list_calls == 1
