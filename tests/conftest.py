from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from river_levels.config import Settings
from river_levels.entrypoints.api.app import create_app
from tests.helpers import SENSITIVE, closed_local_port


@pytest.fixture
def allowed_origin() -> str:
    return "http://allowed.test"


@pytest.fixture
def unreachable_database_url() -> str:
    """A database URL, with a password, for a local port that nothing listens on."""
    return f"postgresql://app:{SENSITIVE}@127.0.0.1:{closed_local_port()}/river_levels"


@pytest.fixture
def settings(allowed_origin: str, unreachable_database_url: str) -> Settings:
    """Settings that ignore the developer's .env, so no test can reach a real database."""
    return Settings(
        _env_file=None,
        environment="test",
        cors_origins=[allowed_origin],
        database_url=SecretStr(unreachable_database_url),
        database_connect_timeout_seconds=1,
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client
