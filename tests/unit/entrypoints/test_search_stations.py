"""The station search endpoint against the fake read model and the seed stations."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.search_query import MAX_LIMIT
from river_levels.views import ReadModelUnavailableError
from tests.unit.entrypoints.conftest import CountingReadModel, FailingReadModel, MakeClient

URL = "/api/v1/search/stations"
PROBLEM = "application/problem+json"
VALIDATION = "/problems/validation-error"
ALLOW_ORIGIN = "access-control-allow-origin"


def _references(response: Any) -> list[str]:
    return [result["reference"] for result in response.json()["results"]]


def _assert_problem(response: Any, status: int, type_: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM
    body: dict[str, Any] = response.json()
    assert body["type"] == type_
    assert body["status"] == status
    assert body["instance"] == response.request.url.path
    return body


def test_a_response_has_exactly_this_json(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "wye", "limit": "2"})

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "query": "wye",
        "limit": 2,
        "total": 2,
        "results": [
            {
                "reference": "T1009",
                "label": "Wyebridge",
                "town": "Hay",
                "river_name": "River Wye",
                "location": {"latitude": 52.07, "longitude": -3.13},
                "measures": [
                    {
                        "id": "T1009-level-stage-i-15_min-mASD",
                        "parameter": "level",
                        "qualifier": "Stage",
                    }
                ],
                "matched_on": "label",
            },
            {
                "reference": "T1007",
                "label": "Ross-on-Wye",
                "town": "Ross-on-Wye",
                "river_name": "River Wye",
                "location": {"latitude": 51.91, "longitude": -2.59},
                "measures": [
                    {
                        "id": "T1007-level-stage-i-15_min-mASD",
                        "parameter": "level",
                        "qualifier": "Stage",
                    }
                ],
                "matched_on": "label",
            },
        ],
    }


def test_the_openapi_example_is_a_real_response(api_client: TestClient) -> None:
    example = api_client.get("/openapi.json").json()["components"]["schemas"][
        "StationSearchResponse"
    ]["examples"][0]

    assert api_client.get(URL, params={"q": "wye", "limit": "2"}).json() == example


@pytest.mark.parametrize(
    ("q", "expected", "matched_on"),
    [
        ("kingston", ["T1010"], ["label"]),
        ("upon", ["T1010"], ["town"]),
        ("hay", ["T1009"], ["town"]),
        # River only: every station with a river, all tier 4, so by label.
        ("river", ["T1002", "T1003", "T1004", "T1010", "T1001", "T1006", "T1007", "T1009"], None),
        ("mary", ["T1008"], ["label"]),
        ("T1008", ["T1008"], ["reference"]),
        ("wye ross", ["T1007"], ["label"]),
        ("Ross-on-Wye", ["T1007"], ["label"]),
        ("THAMES", ["T1010"], ["town"]),
        ("ton", [], []),
    ],
)
def test_searches_over_the_seed_stations(
    api_client: TestClient, q: str, expected: list[str], matched_on: list[str] | None
) -> None:
    response = api_client.get(URL, params={"q": q})

    assert response.status_code == 200
    assert _references(response) == expected
    if matched_on is not None:
        assert [result["matched_on"] for result in response.json()["results"]] == matched_on


def test_no_results_is_a_200_with_an_empty_list(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "zebra"})

    assert response.status_code == 200
    assert response.json() == {"query": "zebra", "limit": 10, "total": 0, "results": []}


def test_the_query_is_echoed_normalised_with_its_case(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "  Wye\u00a0  Ross "})

    assert response.json()["query"] == "Wye Ross"
    assert _references(response) == ["T1007"]


def test_a_station_without_town_or_river_has_nulls(api_client: TestClient) -> None:
    (result,) = api_client.get(URL, params={"q": "st mary"}).json()["results"]

    assert result["town"] is None
    assert result["river_name"] is None
    assert [measure["parameter"] for measure in result["measures"]] == ["rainfall"]


def test_a_station_without_location_or_measures_is_found(api_client: TestClient) -> None:
    hollow = api_client.get(URL, params={"q": "hollow"}).json()["results"][0]
    quiet = api_client.get(URL, params={"q": "quiet"}).json()["results"][0]

    assert hollow["reference"] == "T1003"
    assert hollow["location"] is None
    assert quiet["reference"] == "T1006"
    assert quiet["measures"] == []


def test_a_shared_reference_is_returned_once_as_the_lowest_id(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "kingsmead"})

    assert _references(response) == ["T1004"]
    assert response.json()["results"][0]["label"] == "Kingsmead (first)"


# limit


def test_the_default_limit_is_ten(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "t1"})

    assert response.json()["limit"] == 10
    assert response.json()["total"] == 9
    assert len(response.json()["results"]) == 9


@pytest.mark.parametrize("limit", ["1", "3", "25", "007"])
def test_the_limit_caps_the_results_but_not_the_total(api_client: TestClient, limit: str) -> None:
    body = api_client.get(URL, params={"q": "t1", "limit": limit}).json()

    assert body["limit"] == int(limit)
    assert body["total"] == 9
    assert len(body["results"]) == min(int(limit), 9)


# 422s

BAD_REQUESTS = [
    pytest.param({}, ["query", "q"], "missing", id="q-missing"),
    pytest.param({"q": ""}, ["query", "q"], "string_too_short", id="q-empty"),
    pytest.param({"q": "a"}, ["query", "q"], "string_too_short", id="q-one-letter"),
    pytest.param({"q": "  a  "}, ["query", "q"], "string_too_short", id="q-one-after-trim"),
    pytest.param({"q": "x" * 101}, ["query", "q"], "string_too_long", id="q-too-long"),
    pytest.param({"q": "ab\x00cd"}, ["query", "q"], "value_error", id="q-nul"),
    pytest.param({"q": "ab\tcd"}, ["query", "q"], "value_error", id="q-tab"),
    pytest.param({"q": "ab\ncd"}, ["query", "q"], "value_error", id="q-newline"),
    pytest.param({"q": "ab\x7fcd"}, ["query", "q"], "value_error", id="q-delete"),
    pytest.param({"q": "--"}, ["query", "q"], "value_error", id="q-no-letters"),
    pytest.param({"q": "__"}, ["query", "q"], "value_error", id="q-underscores"),
    pytest.param({"q": "%%"}, ["query", "q"], "value_error", id="q-percents"),
    pytest.param({"q": "wye", "limit": "0"}, ["query", "limit"], "greater_than_equal", id="l-0"),
    pytest.param(
        {"q": "wye", "limit": "000"}, ["query", "limit"], "greater_than_equal", id="l-000"
    ),
    pytest.param({"q": "wye", "limit": "26"}, ["query", "limit"], "less_than_equal", id="l-26"),
    pytest.param(
        {"q": "wye", "limit": "9" * 5000}, ["query", "limit"], "less_than_equal", id="l-huge"
    ),
    pytest.param({"q": "wye", "limit": "-1"}, ["query", "limit"], "int_parsing", id="l-negative"),
    pytest.param({"q": "wye", "limit": "+5"}, ["query", "limit"], "int_parsing", id="l-plus"),
    pytest.param({"q": "wye", "limit": "1e1"}, ["query", "limit"], "int_parsing", id="l-exponent"),
    pytest.param({"q": "wye", "limit": "10.0"}, ["query", "limit"], "int_parsing", id="l-decimal"),
    pytest.param({"q": "wye", "limit": " 5"}, ["query", "limit"], "int_parsing", id="l-space"),
    pytest.param({"q": "wye", "limit": ""}, ["query", "limit"], "int_parsing", id="l-empty"),
    pytest.param({"q": "wye", "limit": "\uff15"}, ["query", "limit"], "int_parsing", id="l-wide"),
    pytest.param({"q": "wye", "limit": "ten"}, ["query", "limit"], "int_parsing", id="l-word"),
    pytest.param({"q": "wye", "lmit": "5"}, ["query", "lmit"], "extra_forbidden", id="unknown"),
]


@pytest.mark.parametrize(("params", "loc", "error_type"), BAD_REQUESTS)
def test_a_bad_parameter_is_a_422_before_the_index_loads(
    api_client: TestClient,
    fake_read_model: CountingReadModel,
    params: dict[str, str],
    loc: list[str],
    error_type: str,
) -> None:
    response = api_client.get(URL, params=params)

    body = _assert_problem(response, 422, VALIDATION)
    assert len(body["errors"]) == 1
    error = body["errors"][0]
    assert error["loc"] == loc
    assert error["type"] == error_type
    assert set(error) == {"loc", "msg", "type"}
    assert fake_read_model.calls == 0


@pytest.mark.parametrize(("params", "loc", "error_type"), BAD_REQUESTS)
def test_a_422_never_repeats_the_rejected_text(
    api_client: TestClient, params: dict[str, str], loc: list[str], error_type: str
) -> None:
    response = api_client.get(URL, params=params)

    for value in params.values():
        if len(value.strip()) > 1:
            assert value not in response.text


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"q": "a"}, "must be at least 2 characters"),
        ({"q": "x" * 101}, "must be at most 100 characters"),
        ({"q": "a\tb"}, "must not contain control characters"),
        ({"q": "--"}, "must contain a letter or digit"),
        ({"q": "wye", "limit": "0"}, "must be at least 1"),
        ({"q": "wye", "limit": "26"}, f"must be at most {MAX_LIMIT}"),
        ({"q": "wye", "limit": "x"}, f"must be a whole number from 1 to {MAX_LIMIT}"),
        ({"q": "wye", "lmit": "5"}, "Unknown query parameter; expected q or limit"),
    ],
)
def test_the_messages(api_client: TestClient, params: dict[str, str], message: str) -> None:
    assert api_client.get(URL, params=params).json()["errors"][0]["msg"] == message


def test_the_length_limits_count_the_normalised_query(api_client: TestClient) -> None:
    exactly_100 = "w" * 50 + " " + "y" * 49

    assert api_client.get(URL, params={"q": exactly_100}).status_code == 200
    assert api_client.get(URL, params={"q": f"   {exactly_100}   "}).status_code == 200
    assert api_client.get(URL, params={"q": "a" + " " * 50 + "b"}).status_code == 200


def test_every_bad_parameter_is_reported(api_client: TestClient) -> None:
    # FastAPI keeps the last copy of a repeated parameter, so limit=0 is checked too.
    response = api_client.get(f"{URL}?q=a&limit=3&limit=0&x=1")

    errors = _assert_problem(response, 422, VALIDATION)["errors"]
    assert [(error["loc"][1], error["type"]) for error in errors] == [
        ("limit", "multiple_values"),
        ("x", "extra_forbidden"),
        ("q", "string_too_short"),
        ("limit", "greater_than_equal"),
    ]


def test_a_repeated_q_is_a_422(api_client: TestClient, fake_read_model: CountingReadModel) -> None:
    response = api_client.get(f"{URL}?q=wye&q=ross")

    body = _assert_problem(response, 422, VALIDATION)
    assert body["errors"] == [
        {"loc": ["query", "q"], "msg": "must be given at most once", "type": "multiple_values"}
    ]
    assert fake_read_model.calls == 0


# The cache, through the app


def test_searches_reuse_one_load(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    for q in ("wy", "wye", "wye r", "wye ro", "wye ross"):
        assert api_client.get(URL, params={"q": q}).status_code == 200

    assert fake_read_model.searchable_calls == 1
    assert fake_read_model.calls == 1


def test_the_database_down_with_no_copy_is_a_503(
    make_client: MakeClient, allowed_origin: str
) -> None:
    client = make_client(FailingReadModel(ReadModelUnavailableError()))

    response = client.get(URL, params={"q": "wye"}, headers={"Origin": allowed_origin})

    _assert_problem(response, 503, "/problems/service-unavailable")
    assert response.headers["retry-after"] == "30"
    assert response.headers[ALLOW_ORIGIN] == allowed_origin
    assert "etag" not in response.headers
    assert response.headers["cache-control"] == "no-store"


def test_the_real_app_starts_and_searches_with_the_database_down(settings: Settings) -> None:
    # The lifespan's own cache over SqlStationReadModel, pointed at a port with nothing on it.
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        response = client.get(URL, params={"q": "wye"})

    _assert_problem(response, 503, "/problems/service-unavailable")


def test_an_unexpected_failure_is_a_500(make_client: MakeClient) -> None:
    client = make_client(FailingReadModel(RuntimeError("boom")))

    response = client.get(URL, params={"q": "wye"})

    _assert_problem(response, 500, "about:blank")
    assert "boom" not in response.text


# HTTP details


def test_head_has_the_status_and_headers_of_get_and_no_body(api_client: TestClient) -> None:
    get = api_client.get(URL, params={"q": "wye"})
    head = api_client.head(URL, params={"q": "wye"})

    assert head.status_code == 200
    assert head.content == b""
    for header in ("content-type", "content-length", "etag", "cache-control"):
        assert head.headers[header] == get.headers[header]


def test_a_200_has_an_etag_and_cache_control(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"q": "wye"})

    assert len(response.headers["etag"]) == 66
    assert response.headers["cache-control"] == "public, max-age=300"


def test_a_matching_etag_is_a_304(api_client: TestClient) -> None:
    etag = api_client.get(URL, params={"q": "wye"}).headers["etag"]

    response = api_client.get(URL, params={"q": "wye"}, headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == etag


def test_the_etag_differs_by_query_and_limit(api_client: TestClient) -> None:
    tags = {
        api_client.get(URL, params=params).headers["etag"]
        for params in ({"q": "wye"}, {"q": "Wye"}, {"q": "wye", "limit": "1"})
    }

    assert len(tags) == 3


@pytest.mark.parametrize(("params", "status"), [({"q": "a"}, 422)])
def test_an_error_is_never_cached(
    api_client: TestClient, params: dict[str, str], status: int
) -> None:
    response = api_client.get(URL, params=params)

    assert response.status_code == status
    assert "etag" not in response.headers
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("q", ["wye", "a"])
def test_cors_allows_an_allowed_origin(api_client: TestClient, allowed_origin: str, q: str) -> None:
    response = api_client.get(URL, params={"q": q}, headers={"Origin": allowed_origin})

    assert response.status_code in {200, 422}
    assert response.headers[ALLOW_ORIGIN] == allowed_origin
    assert "etag" in response.headers["access-control-expose-headers"].casefold()


def test_a_wrong_method_is_a_405(api_client: TestClient) -> None:
    response = api_client.post(URL, params={"q": "wye"})

    assert response.status_code == 405
