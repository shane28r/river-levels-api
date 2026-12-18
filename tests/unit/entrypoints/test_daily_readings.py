"""The daily readings endpoint against the fake read model, with today fixed at ``TODAY``."""

from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.domain.model import DailyReading, Measure
from river_levels.entrypoints.api.app import create_app
from river_levels.entrypoints.api.dependencies import get_now, get_today
from river_levels.views import ReadModelUnavailableError, StationDetail
from tests.fakes import FakeStationReadModel
from tests.integration.views.seed_data import (
    DAILY_MAXIMA,
    FLOW_102,
    LEVEL_101,
    LEVEL_201,
    STATIONS,
)
from tests.unit.entrypoints.conftest import (
    TODAY,
    CountingReadModel,
    FailingReadModel,
    MakeClient,
    use_read_model,
)

URL = "/api/v1/stations/T1001/readings/daily"
DEC = {"start": "2026-12-01", "end": "2026-12-03"}
PROBLEM = "application/problem+json"
ALLOW_ORIGIN = "access-control-allow-origin"


def _measures(body: dict[str, Any]) -> list[dict[str, Any]]:
    measures: list[dict[str, Any]] = body["measures"]
    return measures


# Successful requests


def test_a_response_has_exactly_this_json(api_client: TestClient) -> None:
    response = api_client.get(URL, params=DEC)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "reference": "T1001",
        "start": "2026-12-01",
        "end": "2026-12-03",
        "measures": [
            {
                "id": "T1001-flow--i-15_min-m3_s",
                "parameter": "flow",
                "qualifier": None,
                "unit": "m3/s",
                "readings": [{"date": "2026-12-01", "max_value": 12.5}],
            },
            {
                "id": "T1001-level-stage-i-15_min-mASD",
                "parameter": "level",
                "qualifier": "Stage",
                "unit": "mASD",
                "readings": [
                    {"date": "2026-12-01", "max_value": 0.9},
                    {"date": "2026-12-02", "max_value": 0.4},
                ],
            },
        ],
    }


def test_one_measure_is_returned_when_asked_for(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    response = api_client.get(URL, params={**DEC, "measure": LEVEL_101})

    assert response.status_code == 200
    measures = _measures(response.json())
    assert [measure["id"] for measure in measures] == [LEVEL_101]
    assert measures[0]["readings"] == [
        {"date": "2026-12-01", "max_value": 0.9},
        {"date": "2026-12-02", "max_value": 0.4},
    ]
    assert fake_read_model.daily_calls == [
        ("T1001", LEVEL_101, date(2026, 12, 1), date(2026, 12, 3))
    ]


def test_a_measure_with_no_readings_in_the_range_has_an_empty_list(
    api_client: TestClient,
) -> None:
    body = api_client.get(URL, params={"start": "2026-12-02", "end": "2026-12-03"}).json()

    assert {measure["id"]: measure["readings"] for measure in _measures(body)} == {
        FLOW_102: [],
        LEVEL_101: [{"date": "2026-12-02", "max_value": 0.4}],
    }


def test_a_range_with_no_readings_still_lists_every_measure(api_client: TestClient) -> None:
    body = api_client.get(URL, params={"start": "2026-01-01", "end": "2026-01-31"}).json()

    assert [(measure["id"], measure["readings"]) for measure in _measures(body)] == [
        (FLOW_102, []),
        (LEVEL_101, []),
    ]


def test_a_station_with_no_measures_has_an_empty_list(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/T1006/readings/daily", params=DEC)

    assert response.status_code == 200
    assert response.json()["measures"] == []


def test_only_the_stations_own_readings_are_returned(api_client: TestClient) -> None:
    body = api_client.get("/api/v1/stations/T1002/readings/daily", params=DEC).json()

    assert [measure["id"] for measure in _measures(body)] == [LEVEL_201]
    assert _measures(body)[0]["readings"] == [{"date": "2026-12-01", "max_value": 1.1}]


@pytest.mark.parametrize(
    ("params", "start", "end"),
    [
        pytest.param({}, "2025-12-19", "2026-12-18", id="neither"),
        pytest.param({"start": "2026-01-01"}, "2026-01-01", "2026-12-31", id="only-start"),
        pytest.param({"end": "2026-06-30"}, "2025-07-01", "2026-06-30", id="only-end"),
    ],
)
def test_defaults_are_applied_and_echoed(
    api_client: TestClient,
    fake_read_model: CountingReadModel,
    params: dict[str, str],
    start: str,
    end: str,
) -> None:
    response = api_client.get(URL, params=params)

    assert response.status_code == 200
    body = response.json()
    assert (body["start"], body["end"]) == (start, end)
    assert fake_read_model.daily_calls == [
        ("T1001", None, date.fromisoformat(start), date.fromisoformat(end))
    ]


def test_the_default_range_includes_todays_readings(make_client: MakeClient) -> None:
    station = StationDetail(
        reference="S1", label="S", measures=(Measure(id="m", parameter="level"),)
    )
    readings = [DailyReading(TODAY, "m", 1.0), DailyReading(date(2025, 12, 18), "m", 2.0)]
    client = make_client(FakeStationReadModel(stations=[station], readings=readings))

    body = client.get("/api/v1/stations/S1/readings/daily").json()

    # 2025-12-18 is 366 days back, one day outside the default range.
    assert _measures(body)[0]["readings"] == [{"date": "2026-12-18", "max_value": 1.0}]


def test_a_range_past_today_is_allowed(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"start": "2026-12-01", "end": "2027-12-01"})

    assert response.status_code == 200
    assert response.json()["end"] == "2027-12-01"


def test_a_range_of_exactly_the_limit_is_allowed(api_client: TestClient) -> None:
    # 2022-01-01 to 2026-12-31 is 1826 days; to 2027-01-01 is 1827, the default limit.
    response = api_client.get(URL, params={"start": "2022-01-01", "end": "2027-01-01"})

    assert response.status_code == 200


def test_the_reference_is_percent_decoded(make_client: MakeClient) -> None:
    station = StationDetail(reference="A B", label="Spaced")
    client = make_client(FakeStationReadModel(stations=[station]))

    response = client.get("/api/v1/stations/A%20B/readings/daily", params=DEC)

    assert response.status_code == 200
    assert response.json()["reference"] == "A B"


def test_the_reference_is_matched_exactly(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/stations/t1001/readings/daily", params=DEC)

    assert response.status_code == 404


def test_the_measure_is_matched_exactly(api_client: TestClient) -> None:
    response = api_client.get(URL, params={**DEC, "measure": LEVEL_101.upper()})

    assert response.status_code == 404
    assert response.json()["type"] == "/problems/measure-not-found"


def test_head_has_the_status_and_headers_of_get_and_no_body(api_client: TestClient) -> None:
    get = api_client.get(URL, params=DEC)
    head = api_client.head(URL, params=DEC)

    assert head.status_code == get.status_code == 200
    for header in ("content-type", "content-length", "etag", "cache-control"):
        assert head.headers[header] == get.headers[header]
    assert head.content == b""


def test_cors_allows_an_allowed_origin_on_a_200(
    api_client: TestClient, allowed_origin: str
) -> None:
    response = api_client.get(URL, params=DEC, headers={"Origin": allowed_origin})

    assert response.status_code == 200
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


def test_the_limit_comes_from_the_settings(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"daily_readings_max_days": 400}))
    use_read_model(app, FakeStationReadModel(stations=STATIONS, readings=DAILY_MAXIMA))

    with TestClient(app) as client:
        ok = client.get(URL, params={"start": "2026-01-01", "end": "2027-02-04"})
        too_long = client.get(URL, params={"start": "2026-01-01", "end": "2027-02-05"})

    assert ok.status_code == 200
    assert too_long.status_code == 422
    assert too_long.json()["errors"][0]["msg"] == (
        "The range from start to end must be at most 400 days"
    )


# Errors


def _assert_problem(response: Any, status: int, type_: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM
    body: dict[str, Any] = response.json()
    assert body["type"] == type_
    assert body["status"] == status
    assert body["instance"] == response.request.url.path
    return body


def test_an_unknown_station_is_a_404(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    response = api_client.get("/api/v1/stations/NOPE/readings/daily", params=DEC)

    body = _assert_problem(response, 404, "/problems/station-not-found")
    assert "NOPE" in body["detail"]
    assert fake_read_model.daily_calls == []


def test_an_unknown_measure_is_a_404(api_client: TestClient) -> None:
    response = api_client.get(URL, params={**DEC, "measure": LEVEL_201})

    body = _assert_problem(response, 404, "/problems/measure-not-found")
    assert body["title"] == "Measure not found"
    assert body["detail"] == f"Station 'T1001' has no measure '{LEVEL_201}'"


VALIDATION = "/problems/validation-error"

BAD_REQUESTS = [
    pytest.param({"start": "2026-1-01"}, ["query", "start"], "value_error", id="short-month"),
    pytest.param({"end": "2026-13-01"}, ["query", "end"], None, id="month-13"),
    pytest.param({"start": "2026-02-30"}, ["query", "start"], None, id="feb-30"),
    pytest.param(
        {"start": "2026-12-01T00:00:00"}, ["query", "start"], "value_error", id="datetime"
    ),
    pytest.param({"start": "1733011200"}, ["query", "start"], "value_error", id="unix-time"),
    pytest.param({"end": "yesterday"}, ["query", "end"], "value_error", id="word"),
    pytest.param(
        {"start": "\uff12\uff10\uff12\uff16-12-01"},
        ["query", "start"],
        "value_error",
        id="full-width-digits",
    ),
    pytest.param({"start": ""}, ["query", "start"], "value_error", id="empty-date"),
    pytest.param({"measure": "   "}, ["query", "measure"], "value_error", id="blank-measure"),
    pytest.param({"measure": ""}, ["query", "measure"], "value_error", id="empty-measure"),
    pytest.param({"measure": "m" * 256}, ["query", "measure"], None, id="long-measure"),
    pytest.param(
        {"start": "2026-12-03", "end": "2026-12-01"},
        ["query"],
        "date_range_order",
        id="start-after-end",
    ),
    pytest.param(
        {"start": "2020-01-01", "end": "2025-01-01"},
        ["query"],
        "date_range_too_long",
        id="too-long",
    ),
    pytest.param({"end": "9999-12-31"}, ["query", "end"], "date_out_of_range", id="date-max"),
    pytest.param(
        {"start": "9999-06-01"}, ["query", "start"], "date_out_of_range", id="default-end-overflow"
    ),
    pytest.param(
        {"end": "0001-06-01"}, ["query", "end"], "date_out_of_range", id="default-start-overflow"
    ),
]


@pytest.mark.parametrize(("params", "loc", "error_type"), BAD_REQUESTS)
def test_a_bad_parameter_is_a_422_before_any_lookup(
    api_client: TestClient,
    fake_read_model: CountingReadModel,
    params: dict[str, str],
    loc: list[str],
    error_type: str | None,
) -> None:
    response = api_client.get(URL, params=params)

    body = _assert_problem(response, 422, VALIDATION)
    assert len(body["errors"]) == 1
    error = body["errors"][0]
    assert error["loc"] == loc
    if error_type is not None:
        assert error["type"] == error_type
    assert set(error) == {"loc", "msg", "type"}
    assert fake_read_model.calls == 0


@pytest.mark.parametrize(("params", "loc", "error_type"), BAD_REQUESTS)
def test_a_422_never_repeats_the_rejected_text(
    api_client: TestClient, params: dict[str, str], loc: list[str], error_type: str | None
) -> None:
    response = api_client.get(URL, params=params)

    text = response.text
    for value in params.values():
        if value.strip():
            assert value not in text


def test_a_422_also_comes_before_an_unknown_station(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    response = api_client.get("/api/v1/stations/NOPE/readings/daily", params={"start": "x"})

    _assert_problem(response, 422, VALIDATION)
    assert fake_read_model.calls == 0


def test_every_bad_parameter_is_reported(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"start": "x", "end": "y", "measure": " "})

    body = _assert_problem(response, 422, VALIDATION)
    assert sorted(error["loc"][1] for error in body["errors"]) == ["end", "measure", "start"]


def test_the_limit_is_named_in_the_message(api_client: TestClient) -> None:
    response = api_client.get(URL, params={"start": "2020-01-01", "end": "2025-01-01"})

    assert response.json()["errors"][0]["msg"] == (
        "The range from start to end must be at most 1827 days"
    )


def test_the_database_down_is_a_503(make_client: MakeClient, allowed_origin: str) -> None:
    client = make_client(FailingReadModel(ReadModelUnavailableError()))

    response = client.get(URL, params=DEC, headers={"Origin": allowed_origin})

    _assert_problem(response, 503, "/problems/service-unavailable")
    assert response.headers["retry-after"] == "30"
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


def test_the_database_failing_on_the_daily_query_is_a_503(make_client: MakeClient) -> None:
    class DailyFails(FakeStationReadModel):
        def daily_max_readings(
            self, reference: str, measure_id: str | None, start: date, end: date
        ) -> list[DailyReading]:
            raise ReadModelUnavailableError

    client = make_client(DailyFails(stations=STATIONS))

    response = client.get(URL, params=DEC)

    _assert_problem(response, 503, "/problems/service-unavailable")


def test_cors_allows_an_allowed_origin_on_a_422(
    api_client: TestClient, allowed_origin: str
) -> None:
    response = api_client.get(URL, params={"start": "x"}, headers={"Origin": allowed_origin})

    assert response.status_code == 422
    assert response.headers[ALLOW_ORIGIN] == allowed_origin


def test_a_wrong_method_is_a_405(api_client: TestClient) -> None:
    response = api_client.post(URL)

    assert response.status_code == 405
    assert set(response.headers["allow"].split(", ")) == {"GET", "HEAD"}


# Caching


def test_a_200_has_an_etag_and_cache_control(api_client: TestClient) -> None:
    response = api_client.get(URL, params=DEC)

    assert len(response.headers["etag"]) == 66
    assert response.headers["cache-control"] == "public, max-age=300"
    assert api_client.get(URL, params=DEC).headers["etag"] == response.headers["etag"]


def test_a_matching_etag_is_a_304(api_client: TestClient) -> None:
    etag = api_client.get(URL, params=DEC).headers["etag"]

    response = api_client.get(URL, params=DEC, headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == etag


def test_the_etag_differs_by_range_and_measure(api_client: TestClient) -> None:
    tags = {
        api_client.get(URL, params=params).headers["etag"]
        for params in (
            DEC,
            {"start": "2026-12-01", "end": "2026-12-04"},
            {**DEC, "measure": FLOW_102},
        )
    }

    assert len(tags) == 3


@pytest.mark.parametrize(
    ("url", "params", "status"),
    [
        ("/api/v1/stations/NOPE/readings/daily", DEC, 404),
        (URL, {**DEC, "measure": "NOPE"}, 404),
        (URL, {"start": "x"}, 422),
    ],
)
def test_an_error_is_never_cached(
    api_client: TestClient, url: str, params: dict[str, str], status: int
) -> None:
    response = api_client.get(url, params=params)

    assert response.status_code == status
    assert "etag" not in response.headers
    assert response.headers["cache-control"] == "no-store"


def test_now_is_the_current_time_in_utc() -> None:
    before = datetime.now(UTC)
    now = get_now()
    after = datetime.now(UTC)

    assert before <= now <= after
    assert now.utcoffset() == timedelta(0)


def test_today_is_the_utc_date_of_now() -> None:
    late_evening_in_new_york = datetime(2026, 12, 18, 23, 30, tzinfo=timezone(timedelta(hours=-5)))

    assert get_today(datetime(2026, 12, 18, 23, 59, tzinfo=UTC)) == date(2026, 12, 18)
    assert get_today(late_evening_in_new_york.astimezone(UTC)) == date(2026, 12, 19)


# Repeated and unknown parameters


@pytest.mark.parametrize(
    ("query", "name"),
    [
        pytest.param(
            "start=bad&start=2026-12-01&end=2026-12-03", "start", id="start-bad-then-good"
        ),
        pytest.param("start=2026-12-01&end=2026-12-03&end=2026-12-03", "end", id="end-twice"),
        pytest.param(
            f"start=2026-12-01&end=2026-12-03&measure=x&measure={LEVEL_101}",
            "measure",
            id="measure",
        ),
    ],
)
def test_a_repeated_parameter_is_a_422(
    api_client: TestClient, fake_read_model: CountingReadModel, query: str, name: str
) -> None:
    response = api_client.get(f"{URL}?{query}")

    body = _assert_problem(response, 422, VALIDATION)
    assert body["errors"] == [
        {"loc": ["query", name], "msg": "must be given at most once", "type": "multiple_values"}
    ]
    assert "bad" not in response.text
    assert fake_read_model.calls == 0


def test_an_unknown_parameter_is_a_422(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    response = api_client.get(URL, params={"strat": "2026-01-01", "end": "2026-12-03"})

    body = _assert_problem(response, 422, VALIDATION)
    assert body["errors"] == [
        {
            "loc": ["query", "strat"],
            "msg": "Unknown query parameter; expected start, end or measure",
            "type": "extra_forbidden",
        }
    ]
    assert "2026-01-01" not in response.text
    assert fake_read_model.calls == 0


def test_each_bad_name_is_reported_once(api_client: TestClient) -> None:
    response = api_client.get(f"{URL}?a=1&a=2&start=2026-12-01&start=2026-12-01&start=2026-12-01")

    errors = _assert_problem(response, 422, VALIDATION)["errors"]
    assert [(error["loc"][1], error["type"]) for error in errors] == [
        ("a", "extra_forbidden"),
        ("start", "multiple_values"),
    ]


# Caching around midnight


def _client_at(settings: Settings, now: datetime) -> TestClient:
    app = create_app(settings)
    use_read_model(app, FakeStationReadModel(stations=STATIONS, readings=DAILY_MAXIMA))
    app.dependency_overrides[get_now] = lambda: now
    app.dependency_overrides[get_today] = lambda: now.date()
    return TestClient(app)


def test_the_default_range_is_not_cached_past_midnight(settings: Settings) -> None:
    with _client_at(settings, datetime(2026, 12, 18, 23, 58, 20, tzinfo=UTC)) as client:
        default = client.get(URL)
        explicit = client.get(URL, params=DEC)
        only_start = client.get(URL, params={"start": "2026-12-01"})

    assert default.headers["cache-control"] == "public, max-age=100"
    assert explicit.headers["cache-control"] == "public, max-age=300"
    assert only_start.headers["cache-control"] == "public, max-age=300"


def test_the_default_range_keeps_the_setting_far_from_midnight(api_client: TestClient) -> None:
    assert api_client.get(URL).headers["cache-control"] == "public, max-age=300"
