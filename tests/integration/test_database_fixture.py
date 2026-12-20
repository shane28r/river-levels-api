"""The integration fixtures build the right database, isolate tests and enforce read-only."""

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import InternalError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.adapters.database import (
    check_database,
    create_engine_from_settings,
    make_session_factory,
)
from river_levels.config import Settings

ISOLATION_PROBE_ID = 9001


@pytest.mark.parametrize(
    ("table", "rows"),
    [("station", 10), ("station_reading_type", 10), ("station_reading", 10), ("processed_file", 0)],
)
def test_schema_and_seed_are_loaded(connection: Connection, table: str, rows: int) -> None:
    count = connection.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()  # noqa: S608

    assert count == rows


def test_there_is_no_max_reading_per_day_view(connection: Connection) -> None:
    exists = connection.execute(text("SELECT to_regclass('public.max_reading_per_day')")).scalar()

    assert exists is None


def test_seed_timestamps_are_utc_and_readings_cross_midnight(connection: Connection) -> None:
    days = connection.execute(
        text(
            "SELECT (time_stamp AT TIME ZONE 'UTC')::date AS day, max(station_reading) "
            "FROM public.station_reading "
            "WHERE station_reading_type_id = 101 AND time_stamp IS NOT NULL "
            "GROUP BY day ORDER BY day"
        )
    ).all()

    assert [(day.isoformat(), value) for day, value in days] == [
        ("2026-12-01", 0.90),
        ("2026-12-02", 0.40),
        ("2026-12-03", 0.60),
    ]


# Run twice: whichever runs second proves the first one's insert was rolled back.
@pytest.mark.parametrize("attempt", [1, 2])
def test_changes_do_not_leak_between_tests(session: Session, attempt: int) -> None:
    probe = text("SELECT count(*) FROM public.station WHERE id = :id")
    assert session.execute(probe, {"id": ISOLATION_PROBE_ID}).scalar_one() == 0

    session.execute(
        text(
            "INSERT INTO public.station (id, station_reference, lat, lon, "
            "typical_range_low, typical_range_high) VALUES (:id, :ref, 0, 0, -1, -1)"
        ),
        {"id": ISOLATION_PROBE_ID, "ref": f"PROBE{attempt}"},
    )
    session.commit()

    assert session.execute(probe, {"id": ISOLATION_PROBE_ID}).scalar_one() == 1


def test_read_only_session_reads(read_only_session_factory: sessionmaker[Session]) -> None:
    with read_only_session_factory() as session:
        reference = session.execute(
            text("SELECT station_reference FROM public.station WHERE id = 1")
        ).scalar_one()

    assert reference == "T1001"


def test_read_only_session_rejects_writes(
    read_only_session_factory: sessionmaker[Session],
) -> None:
    with read_only_session_factory() as session, pytest.raises(InternalError) as excinfo:
        session.execute(text("DELETE FROM public.station_reading"))

    assert "read-only transaction" in str(excinfo.value.orig)


def test_production_engine_answers_select_1(engine: Engine) -> None:
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


def test_check_database_is_true_against_a_running_server(engine: Engine) -> None:
    assert check_database(engine) is True


def test_seed_has_readings_with_no_timestamp_and_no_type(connection: Connection) -> None:
    ids = connection.execute(
        text(
            "SELECT id FROM public.station_reading "
            "WHERE time_stamp IS NULL OR station_reading_type_id IS NULL ORDER BY id"
        )
    ).scalars()

    assert list(ids) == [1009, 1010]


@pytest.mark.parametrize(
    ("sequence", "table"),
    [
        ("station_seq", "station"),
        ("station_reading_type_seq", "station_reading_type"),
        ("station_reading_seq", "station_reading"),
    ],
)
def test_sequences_start_past_the_seeded_ids(
    connection: Connection, sequence: str, table: str
) -> None:
    next_id = connection.execute(text(f"SELECT nextval('public.{sequence}')")).scalar_one()
    max_id = connection.execute(text(f"SELECT max(id) FROM public.{table}")).scalar_one()  # noqa: S608

    assert next_id > max_id


def test_read_only_does_not_stick_to_pooled_connections(test_settings: Settings) -> None:
    # A fresh engine whose pool only ever opens one connection, so both uses below get it.
    engine = create_engine_from_settings(test_settings)
    pid = text("SELECT pg_backend_pid()")
    try:
        with make_session_factory(engine)() as session:
            read_only_pid = session.execute(pid).scalar_one()
            assert session.execute(text("SHOW transaction_read_only")).scalar_one() == "on"

        with engine.connect() as connection:
            assert connection.execute(pid).scalar_one() == read_only_pid
            assert connection.execute(text("SHOW transaction_read_only")).scalar_one() == "off"
            connection.execute(text("CREATE TEMPORARY TABLE probe (id int)"))
            connection.rollback()
    finally:
        engine.dispose()
