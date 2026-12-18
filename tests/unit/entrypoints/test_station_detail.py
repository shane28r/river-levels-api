from fastapi.testclient import TestClient

from river_levels.views import StationDetail
from tests.fakes import FakeStationReadModel
from tests.unit.entrypoints.conftest import CountingReadModel, MakeClient

URL = "/api/v1/stations"


def test_a_station_has_exactly_this_json(api_client: TestClient) -> None:
    response = api_client.get(f"{URL}/T1001")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "reference": "T1001",
        "label": "Millbrook Weir",
        "town": "Millbrook",
        "river_name": "River Test",
        "ea_area": "Thames",
        "ea_region": "South East",
        "location": {"latitude": 51.5, "longitude": -0.12},
        "typical_range": {"low": 0.2, "high": 1.5},
        "measures": [
            {
                "id": "T1001-flow--i-15_min-m3_s",
                "parameter": "flow",
                "qualifier": None,
                "datum_type": None,
                "period_seconds": 900,
                "unit": "m3/s",
                "value_type": "instantaneous",
            },
            {
                "id": "T1001-level-stage-i-15_min-mASD",
                "parameter": "level",
                "qualifier": "Stage",
                "datum_type": "mASD",
                "period_seconds": 900,
                "unit": "mASD",
                "value_type": "instantaneous",
            },
        ],
    }


def test_a_station_without_a_typical_range_has_null(api_client: TestClient) -> None:
    body = api_client.get(f"{URL}/T1002").json()

    assert "typical_range" in body
    assert body["typical_range"] is None


def test_a_station_without_a_location_has_null(api_client: TestClient) -> None:
    assert api_client.get(f"{URL}/T1003").json()["location"] is None


def test_missing_text_is_null_not_left_out(make_client: MakeClient) -> None:
    bare = StationDetail(reference="B1", label="Bare")
    client = make_client(FakeStationReadModel(stations=[bare]))

    body = client.get(f"{URL}/B1").json()

    assert body == {
        "reference": "B1",
        "label": "Bare",
        "town": None,
        "river_name": None,
        "ea_area": None,
        "ea_region": None,
        "location": None,
        "typical_range": None,
        "measures": [],
    }


def test_the_reference_is_matched_exactly(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    response = api_client.get(f"{URL}/t1001")

    assert response.status_code == 404
    assert fake_read_model.references == ["t1001"]


def test_a_percent_encoded_reference_is_decoded_before_the_lookup(
    api_client: TestClient, fake_read_model: CountingReadModel
) -> None:
    # Only %20 here: Starlette's TestClient decodes the path a second time, so "%25" can't be
    # tested through it. Uvicorn decodes once.
    api_client.get(f"{URL}/%20T1001")

    assert fake_read_model.references == [" T1001"]


def test_a_reference_with_a_space_is_found(make_client: MakeClient) -> None:
    station = StationDetail(reference="A B", label="Spaced")
    client = make_client(FakeStationReadModel(stations=[station]))

    response = client.get(f"{URL}/A%20B")

    assert response.status_code == 200
    assert response.json()["reference"] == "A B"


def test_an_unknown_station_is_a_404_problem(api_client: TestClient) -> None:
    response = api_client.get(f"{URL}/NOPE")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "/problems/station-not-found",
        "title": "Station not found",
        "status": 404,
        "detail": "No station with reference 'NOPE'",
        "instance": "/api/v1/stations/NOPE",
    }
