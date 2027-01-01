"""`db/daily_maximums.sql`: what the refresh puts in the table, and that it is safe to repeat."""

from datetime import date
from typing import Any

import psycopg
import pytest
from sqlalchemy import URL, Connection, bindparam, text

from river_levels.views.sql import DAILY_MAX_SQL
from tests.integration.conftest import DB_DIR
from tests.integration.sql_files import load_sql_file
from tests.integration.views.raw_daily_maxima import RAW_DAILY_MAX_SQL

LEVEL = 101
SEEDED = {
    (101, date(2026, 12, 1)): 0.90,
    (101, date(2026, 12, 2)): 0.40,
    (102, date(2026, 12, 1)): 12.50,
    (201, date(2026, 12, 1)): 1.10,
}
LAST_SEEDED_READING = 1010


def add_reading(connection: Connection, reading_id: int, at: str, value: str) -> None:
    connection.execute(
        text(
            "INSERT INTO public.station_reading "
            "(id, station_id, station_reading_type_id, time_stamp, station_reading) "
            "VALUES (:id, 1, 101, CAST(:at AS timestamptz), CAST(:value AS float8))"
        ),
        {"id": reading_id, "at": at, "value": value},
    )


def refresh(connection: Connection, batch_size: int = 5_000_000) -> int:
    """Refresh inside the test's transaction. Returns how many batches it took."""
    batches = 0
    statement = text("SELECT public.add_next_daily_maximums(:batch_size)")
    while connection.execute(statement, {"batch_size": batch_size}).scalar_one():
        batches += 1
    return batches


def table(connection: Connection) -> dict[tuple[int, date], float]:
    rows = connection.execute(
        text("SELECT station_reading_type_id, day, max_value FROM public.daily_maximum")
    )
    return {(row.station_reading_type_id, row.day): row.max_value for row in rows}


def progress(connection: Connection) -> int:
    value: int = connection.execute(
        text("SELECT last_reading_id FROM public.daily_maximum_progress")
    ).scalar_one()
    return value


def empty(connection: Connection) -> None:
    """The README's first step for rebuilding the table."""
    connection.execute(text("TRUNCATE public.daily_maximum"))
    connection.execute(text("UPDATE public.daily_maximum_progress SET last_reading_id = 0"))


def test_the_seed_readings_are_in_the_table(connection: Connection) -> None:
    assert table(connection) == SEEDED
    assert progress(connection) == LAST_SEEDED_READING


@pytest.mark.parametrize("station_id", range(1, 11))
def test_the_table_gives_the_same_answers_as_the_raw_readings(
    connection: Connection, station_id: int
) -> None:
    measures = list(
        connection.execute(
            text("SELECT measure FROM public.station_reading_type WHERE station_id = :id"),
            {"id": station_id},
        ).scalars()
    )
    which: dict[str, Any] = {"station_id": station_id, "measure_ids": measures or ["none"]}

    def rows(sql: str, **dates: object) -> list[tuple[Any, ...]]:
        statement = text(sql).bindparams(bindparam("measure_ids", expanding=True))
        return [tuple(row) for row in connection.execute(statement, {**which, **dates})]

    raw = rows(
        RAW_DAILY_MAX_SQL, from_ts="2026-11-01T00:00:00+00:00", to_ts="2027-01-01T00:00:00+00:00"
    )

    assert rows(DAILY_MAX_SQL, start=date(2026, 11, 1), end=date(2026, 12, 31)) == raw
    assert bool(raw) == (station_id in {1, 2})


def test_with_nothing_new_a_refresh_does_nothing(connection: Connection) -> None:
    assert refresh(connection) == 0
    assert table(connection) == SEEDED


def test_an_older_day_loaded_later_is_added(connection: Connection) -> None:
    add_reading(connection, 2001, "2022-03-01 10:00:00+00", "0.3")

    refresh(connection)

    assert table(connection) == {**SEEDED, (LEVEL, date(2022, 3, 1)): 0.3}


@pytest.mark.parametrize(("value", "expected"), [("2.5", 2.5), ("0.1", 0.90)])
def test_a_later_reading_only_raises_a_days_maximum(
    connection: Connection, value: str, expected: float
) -> None:
    add_reading(connection, 2001, "2026-12-01 23:59:00+00", value)

    refresh(connection)

    assert table(connection) == {**SEEDED, (LEVEL, date(2026, 12, 1)): expected}


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_a_day_with_no_usable_reading_has_no_row(connection: Connection, value: str) -> None:
    add_reading(connection, 2001, "2026-12-05 10:00:00+00", value)

    assert refresh(connection) == 1
    assert table(connection) == SEEDED
    assert progress(connection) == 2001


def test_emptying_the_table_and_refreshing_rebuilds_it(connection: Connection) -> None:
    empty(connection)

    refresh(connection)

    assert table(connection) == SEEDED


def test_small_batches_give_the_same_result(connection: Connection) -> None:
    empty(connection)
    connection.execute(text("UPDATE public.daily_maximum_progress SET last_reading_id = 1000"))

    assert refresh(connection, batch_size=1) == 10
    assert table(connection) == SEEDED


def test_a_stopped_refresh_carries_on_from_its_last_batch(own_database_url: URL) -> None:
    """Uses the procedure, which commits as it goes, so the test needs its own database."""
    conninfo = own_database_url.set(drivername="postgresql").render_as_string(hide_password=False)
    rows = "SELECT station_reading_type_id, day, max_value FROM public.daily_maximum"
    with psycopg.connect(conninfo, autocommit=True) as database:
        database.execute("TRUNCATE public.daily_maximum")
        database.execute("UPDATE public.daily_maximum_progress SET last_reading_id = 1000")
        # Reading 1006 is the flow. Refuse its row, so the second batch of five fails.
        database.execute(
            "ALTER TABLE public.daily_maximum ADD CONSTRAINT stop CHECK (max_value < 10)"
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            database.execute("CALL public.refresh_daily_maximums(5)")

        saved = database.execute(
            "SELECT last_reading_id FROM public.daily_maximum_progress"
        ).fetchone()
        assert saved == (1005,)
        assert len(database.execute(rows).fetchall()) == 2

        database.execute("ALTER TABLE public.daily_maximum DROP CONSTRAINT stop")
        database.execute("CALL public.refresh_daily_maximums(5)")

        assert {(row[0], row[1]): row[2] for row in database.execute(rows)} == SEEDED


def test_running_the_file_again_keeps_the_table(own_database_url: URL) -> None:
    conninfo = own_database_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(conninfo) as database:
        load_sql_file(database, DB_DIR / "daily_maximums.sql")
        count = database.execute("SELECT count(*) FROM public.daily_maximum").fetchone()
        saved = database.execute(
            "SELECT last_reading_id FROM public.daily_maximum_progress"
        ).fetchone()

    assert count == (len(SEEDED),)
    assert saved == (LAST_SEEDED_READING,)
