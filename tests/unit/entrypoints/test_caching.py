import hashlib

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.caching import if_none_match
from river_levels.views import StationDetail
from tests.fakes import FakeStationReadModel
from tests.integration.views.seed_data import STATIONS, T1001
from tests.unit.entrypoints.conftest import MakeClient, use_read_model

LIST = "/api/v1/stations"
DETAIL = "/api/v1/stations/T1001"


@pytest.mark.parametrize("url", [LIST, DETAIL])
def test_a_strong_etag_is_sent_and_stays_the_same(api_client: TestClient, url: str) -> None:
    first = api_client.get(url)
    second = api_client.get(url)

    etag = first.headers["etag"]
    assert etag.startswith('"')
    assert etag.endswith('"')
    assert len(etag) == 66  # SHA-256 in hex, quoted
    assert second.headers["etag"] == etag


def test_the_etag_changes_when_the_data_changes(make_client: MakeClient) -> None:
    before = make_client(FakeStationReadModel(stations=STATIONS))
    renamed = StationDetail(reference="T1001", label="Millbrook Weir (renamed)")
    after = make_client(FakeStationReadModel(stations=[renamed, *STATIONS[1:]]))

    assert before.get(LIST).headers["etag"] != after.get(LIST).headers["etag"]
    assert before.get(DETAIL).headers["etag"] != after.get(DETAIL).headers["etag"]
    # Another station's detail is unchanged, and so is its tag.
    assert (
        before.get("/api/v1/stations/T1002").headers["etag"]
        == (after.get("/api/v1/stations/T1002").headers["etag"])
    )


@pytest.mark.parametrize("url", [LIST, DETAIL])
def test_a_matching_etag_gets_a_304_with_no_body(api_client: TestClient, url: str) -> None:
    etag = api_client.get(url).headers["etag"]

    response = api_client.get(url, headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == etag
    assert response.headers["cache-control"] == "public, max-age=300"


@pytest.mark.parametrize(
    "header",
    ["*", 'W/"{etag}"', '"other", "{etag}"', '"other",W/"{etag}"'],
)
def test_star_weak_and_listed_tags_match(api_client: TestClient, header: str) -> None:
    etag = api_client.get(LIST).headers["etag"]

    response = api_client.get(LIST, headers={"If-None-Match": header.format(etag=etag[1:-1])})

    assert response.status_code == 304


def test_a_different_etag_gets_the_full_response(api_client: TestClient) -> None:
    response = api_client.get(LIST, headers={"If-None-Match": '"not-the-tag"'})

    assert response.status_code == 200
    assert response.json()["stations"]


def test_the_body_is_the_bytes_the_etag_was_computed_from(api_client: TestClient) -> None:
    response = api_client.get(DETAIL)

    assert response.headers["etag"] == f'"{hashlib.sha256(response.content).hexdigest()}"'


def test_cache_control_comes_from_settings(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"cache_max_age_seconds": 60}))
    use_read_model(app, FakeStationReadModel(stations=[T1001]))

    with TestClient(app) as client:
        response = client.get(LIST)

    assert response.headers["cache-control"] == "public, max-age=60"


def test_errors_have_no_etag_and_are_not_stored(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/NOPE")

    assert response.status_code == 404
    assert "etag" not in response.headers
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("header", "matches"),
    [
        (None, False),
        ("", False),
        ('"abc"', True),
        (' "x" , "abc" ', True),
        ('W/"abc"', True),
        ('"abcd"', False),
        ("abc", False),
        ("*", True),
    ],
)
def test_if_none_match_parsing(header: str | None, matches: bool) -> None:
    assert if_none_match(header, '"abc"') is matches
