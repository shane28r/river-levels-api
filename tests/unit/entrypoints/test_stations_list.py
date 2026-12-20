from fastapi.testclient import TestClient

from tests.fakes import FakeStationReadModel
from tests.unit.entrypoints.conftest import CountingReadModel, MakeClient

URL = "/api/v1/stations"


def _entry(response_json: dict[str, list[dict[str, object]]], reference: str) -> dict[str, object]:
    return next(entry for entry in response_json["stations"] if entry["reference"] == reference)


def test_lists_every_station_in_reference_order(api_client: TestClient) -> None:
    response = api_client.get(URL)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert list(body) == ["stations"]
    assert [entry["reference"] for entry in body["stations"]] == [
        "T1001",
        "T1002",
        "T1003",
        "T1004",
        "T1006",
        "T1007",
        "T1008",
        "T1009",
        "T1010",
    ]


def test_a_list_entry_has_exactly_this_json(api_client: TestClient) -> None:
    entry = _entry(api_client.get(URL).json(), "T1001")

    assert entry == {
        "reference": "T1001",
        "label": "Millbrook Weir",
        "location": {"latitude": 51.5, "longitude": -0.12},
        "measures": [
            {"id": "T1001-flow--i-15_min-m3_s", "parameter": "flow", "qualifier": None},
            {"id": "T1001-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"},
        ],
    }


def test_a_station_without_a_location_has_a_null_location(api_client: TestClient) -> None:
    entry = _entry(api_client.get(URL).json(), "T1003")

    assert "location" in entry
    assert entry["location"] is None


def test_a_station_without_measures_has_an_empty_list(api_client: TestClient) -> None:
    assert _entry(api_client.get(URL).json(), "T1006")["measures"] == []


def test_no_stations_is_an_empty_list(make_client: MakeClient) -> None:
    client = make_client(FakeStationReadModel())

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"stations": []}


def test_each_request_reads_the_read_model_again(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    api_client.get(URL)
    api_client.get(URL)

    assert fake_read_model.list_calls == 2
