"""Fixtures that give integration tests a throwaway, seeded PostgreSQL database.

The server comes from ``RIVER_LEVELS_TEST_DATABASE_URL`` (environment or ``.env``), separate
from the app's own database URL. Each run creates ``river_levels_test_<hex>`` on that server,
loads ``db/schema.sql``, ``db/seed.sql`` and ``db/daily_maximums.sql``, and drops that database, and
only that one, at the end. Each test runs inside a transaction that is rolled back afterwards.
"""

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, Connection, Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.adapters.database import create_engine_from_settings, make_session_factory
from river_levels.config import Settings
from tests.integration.sql_files import load_sql_file

INTEGRATION_DIR = Path(__file__).parent
DB_DIR = INTEGRATION_DIR.parents[1] / "db"
SETTING = "RIVER_LEVELS_TEST_DATABASE_URL"
TEST_DATABASE_PREFIX = "river_levels_test_"
CONNECT_TIMEOUT_SECONDS = 5


class TestDatabaseSettings(BaseSettings):
    """Where the integration tests may create their throwaway database."""

    # Not a test class, despite the name.
    __test__ = False

    model_config = SettingsConfigDict(
        env_prefix="RIVER_LEVELS_TEST_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr | None = None


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every test in this folder ``integration``, before ``-m`` selects tests."""
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


def _parse_url(value: SecretStr) -> URL | None:
    """Parse the URL, or return None. Parse errors could echo the value, so they are dropped."""
    try:
        url = make_url(value.get_secret_value())
    except (ArgumentError, ValueError):
        return None
    return url if url.get_backend_name() in {"postgresql", "postgres"} else None


def _libpq_conninfo(url: URL) -> str:
    """The URL in the plain ``postgresql://`` form that psycopg.connect accepts."""
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _connect(url: URL, *, autocommit: bool = False) -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(
        _libpq_conninfo(url), connect_timeout=CONNECT_TIMEOUT_SECONDS, autocommit=autocommit
    )


@pytest.fixture(scope="session")
def test_server_url() -> URL:
    """The test server's URL, checked to be reachable. Fails the run, never skips it."""
    configured = TestDatabaseSettings().database_url
    if configured is None:
        pytest.fail(
            f"{SETTING} is not set. Point it at a PostgreSQL server where the test user may "
            "create databases, for example "
            "postgresql://postgres:<password>@localhost:5432/postgres",
            pytrace=False,
        )
    url = _parse_url(configured)
    if url is None:
        pytest.fail(f"{SETTING} is not a valid PostgreSQL URL.", pytrace=False)
    try:
        with _connect(url):
            reachable = True
    except psycopg.OperationalError:
        reachable = False
    # Fail outside the except block, so the report is the hint alone, not a driver traceback.
    if not reachable:
        pytest.fail(
            f"Could not connect to the test PostgreSQL server in {SETTING} "
            f"({url.host}:{url.port or 5432}). Check that the server is running and that the "
            "URL and credentials are right.",
            pytrace=False,
        )
    return url


@contextmanager
def _seeded_database(server_url: URL) -> Iterator[URL]:
    """Create a uniquely named database, load the schema and seed data, and drop it after."""
    name = f"{TEST_DATABASE_PREFIX}{secrets.token_hex(4)}"
    try:
        with _connect(server_url, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
    except psycopg.errors.InsufficientPrivilege:
        created = False
    # Fail outside the except block, so the report is the hint alone.
    if not created:
        pytest.fail(
            f"The user in {SETTING} may not create databases. Grant it the CREATEDB right "
            "(ALTER ROLE <user> CREATEDB) or use a user that has it, such as postgres.",
            pytrace=False,
        )
    database_url = server_url.set(database=name)
    try:
        # The dump changes search_path for its own session, so load on a connection
        # that is closed straight afterwards.
        with _connect(database_url) as loader:
            load_sql_file(loader, DB_DIR / "schema.sql")
            load_sql_file(loader, DB_DIR / "seed.sql")
            load_sql_file(loader, DB_DIR / "daily_maximums.sql")
        # The procedure commits as it goes, so it can't run inside a transaction.
        with _connect(database_url, autocommit=True) as refresher:
            refresher.execute("CALL public.refresh_daily_maximums()")
        yield database_url.set(drivername="postgresql+psycopg")
    finally:
        with _connect(server_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture(scope="session")
def test_database_url(test_server_url: URL) -> Iterator[URL]:
    """The seeded database the tests share. They must leave it as they found it."""
    with _seeded_database(test_server_url) as url:
        yield url


@pytest.fixture
def own_database_url(test_server_url: URL) -> Iterator[URL]:
    """A seeded database for one test alone, for tests that have to commit their changes."""
    with _seeded_database(test_server_url) as url:
        yield url


@pytest.fixture(scope="session")
def test_settings(test_database_url: URL) -> Settings:
    """App settings pointing at the test database."""
    return Settings(
        environment="test",
        database_url=SecretStr(test_database_url.render_as_string(hide_password=False)),
    )


@pytest.fixture(scope="session")
def engine(test_settings: Settings) -> Iterator[Engine]:
    """The production engine, built the same way as in the app, on the test database."""
    engine = create_engine_from_settings(test_settings)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def read_only_session_factory(engine: Engine) -> sessionmaker[Session]:
    """The read-only session factory the API uses."""
    return make_session_factory(engine)


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """A connection inside a transaction that is rolled back after the test."""
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    """A writable session in the test's transaction. Commits become savepoints."""
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        yield session
