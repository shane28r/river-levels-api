from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app


@pytest.fixture
def allowed_origin() -> str:
    return "http://allowed.test"


@pytest.fixture
def settings(allowed_origin: str) -> Settings:
    return Settings(environment="test", cors_origins=[allowed_origin])


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client
