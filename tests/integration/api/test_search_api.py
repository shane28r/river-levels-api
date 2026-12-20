"""The station search end to end: real lifespan, the search cache over SqlStationReadModel, and
the seeded database.

The expected body is written out by hand from ``seed.sql``, not built with the code under test.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app

URL = "/api/v1/search/stations"


@pytest.fixture(scope="module")
def api_client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as client:
        yield client


def test_a_search_matches_the_seed_data(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "kingston"})

    assert response.status_code == 200
    assert response.json() == {
        "query": "kingston",
        "limit": 10,
        "total": 1,
        "results": [
            {
                "reference": "T1010",
                "label": "Kingston",
                "town": "Kingston upon Thames",
                "river_name": "River Thames",
                "location": {"latitude": 51.41, "longitude": -0.31},
                "measures": [
                    {
                        "id": "T1010-level-stage-i-15_min-mASD",
                        "parameter": "level",
                        "qualifier": "Stage",
                    }
                ],
                "matched_on": "label",
            }
        ],
    }


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("wye", ["T1009", "T1007"]),  # label start, then a later label word
        ("thames", ["T1010"]),  # town and river
        ("upon", ["T1010"]),  # a later word of the town
        ("hay", ["T1009"]),  # town only
        ("mary", ["T1008"]),  # after an apostrophe; no town or river
        ("t1004", ["T1004"]),  # reference; two rows share it, listed once
        ("wye ross", ["T1007"]),  # two terms
        ("ton", []),  # never the middle of a word
    ],
)
def test_searches_against_postgresql(api_client: TestClient, q: str, expected: list[str]) -> None:
    response = api_client.get(URL, params={"q": q})

    assert response.status_code == 200
    assert [result["reference"] for result in response.json()["results"]] == expected


def test_the_shared_reference_is_the_lowest_id(api_client: TestClient) -> None:
    (result,) = api_client.get(URL, params={"q": "t1004"}).json()["results"]

    assert result["label"] == "Kingsmead (first)"
    assert result["measures"][0]["id"] == "T1004-level-stage-i-15_min-mASD"


def test_a_bad_query_is_a_422(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "a"})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
