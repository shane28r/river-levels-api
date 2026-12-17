"""SQLAlchemy engine and sessions for the PostgreSQL database the Java ingestor writes.

The API only reads this database, so sessions run read-only transactions by default
(see ``docs/adr/0002-read-the-java-schema.md``).
"""

import functools
import logging
from collections.abc import Callable

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.config import Settings

logger = logging.getLogger(__name__)

# How long the database check lets SELECT 1 run once connected.
CHECK_STATEMENT_TIMEOUT = "2s"

DatabaseCheck = Callable[[], bool]
"""A no-argument check that returns True when the database answers."""


def create_engine_from_settings(settings: Settings) -> Engine:
    """Build the process-wide engine. Opens no connection until one is needed."""
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )


def read_only_engine(engine: Engine) -> Engine:
    """Return a view of ``engine`` whose transactions are read-only. It shares the pool.

    PostgreSQL rejects any write in a read-only transaction. SQLAlchemy resets the setting
    when a connection goes back to the pool, so other users of the pool are not affected.
    """
    return engine.execution_options(postgresql_readonly=True)


def make_session_factory(engine: Engine, *, read_only: bool = True) -> sessionmaker[Session]:
    """Return a session factory whose transactions are read-only unless ``read_only=False``.

    ``read_only=False`` is for tests that set up data and for later features that write;
    the API never uses it.
    """
    bind = read_only_engine(engine) if read_only else engine
    return sessionmaker(bind=bind, expire_on_commit=False)


def check_database(engine: Engine) -> bool:
    """Return True when the database answers ``SELECT 1``, and False on any database error.

    The worst case is the engine's connect timeout plus ``CHECK_STATEMENT_TIMEOUT``.
    Failures are logged with the driver's message, which names the host but never the
    password. Callers only see the boolean.
    """
    try:
        with engine.connect() as connection:
            connection.execute(text(f"SET LOCAL statement_timeout = '{CHECK_STATEMENT_TIMEOUT}'"))
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        logger.warning("Database check failed: %s: %s", type(error).__name__, _summary(error))
        return False
    return True


def make_database_check(engine: Engine) -> DatabaseCheck:
    """Bind ``check_database`` to ``engine``, so callers need no SQLAlchemy types."""
    return functools.partial(check_database, engine)


def _summary(error: SQLAlchemyError) -> str:
    """The driver's message on one line, without SQLAlchemy's SQL echo and help link."""
    detail = error.orig if isinstance(error, DBAPIError) else error
    return " ".join(str(detail).split())
