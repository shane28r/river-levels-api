"""The PostgreSQL read model against the seeded test database (see ``db/seed.sql``)."""

import logging
import re
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from sqlalchemy import URL, Connection, Engine, bindparam, create_engine, event, text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from river_levels.adapters.database import make_session_factory
from river_levels.config import Settings
from river_levels.domain.exceptions import MeasureNotFoundError, StationNotFoundError
from river_levels.domain.model import DailyReading
from river_levels.views import ReadModelUnavailableError, SqlStationReadModel
from river_levels.views.sql import DAILY_MAX_SQL
from tests.integration.views.seed_data import (
    DEC_1,
    DEC_2,
    DEC_3,
    FLOW_102,
    LEVEL_101,
    LEVEL_201,
    STATIONS,
    T1001,
)

LOGGER = "river_levels.views"
SAVEPOINT_COMMAND = re.compile(r"\s*(SAVEPOINT|RELEASE SAVEPOINT|ROLLBACK TO SAVEPOINT)\b")


@pytest.fixture
def read_model(read_only_session_factory: sessionmaker[Session]) -> SqlStationReadModel:
    """The read model as the API builds it: read-only sessions on the seeded database."""
    return SqlStationReadModel(read_only_session_factory)


@pytest.fixture
def writable_read_model(connection: Connection) -> SqlStationReadModel:
    """A read model that sees rows the test inserted in its rolled-back transaction."""
    return SqlStationReadModel(
        sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
    )


def insert_station(connection: Connection, station_id: int, **overrides: Any) -> None:
    fields: dict[str, Any] = {
        "id": station_id,
        "station_reference": f"X{station_id}",
        "label": f"Inserted {station_id}",
        "lat": 52.0,
        "lon": -1.0,
        "typical_range_low": 0.1,
        "typical_range_high": 1.0,
    }
    fields.update(overrides)
    connection.execute(
        text(
            "INSERT INTO public.station (id, station_reference, label, lat, lon, "
            "typical_range_low, typical_range_high) VALUES (:id, :station_reference, :label, "
            ":lat, :lon, :typical_range_low, :typical_range_high)"
        ),
        fields,
    )


def insert_type(connection: Connection, type_id: int, station_id: int, measure: str) -> None:
    connection.execute(
        text(
            "INSERT INTO public.station_reading_type (id, station_id, measure, parameter, period) "
            "VALUES (:id, :station_id, :measure, 'level', 900)"
        ),
        {"id": type_id, "station_id": station_id, "measure": measure},
    )


def insert_reading(
    connection: Connection,
    reading_id: int,
    type_id: int,
    at: str,
    value: str,
    *,
    station_id: int = 1,
) -> None:
    connection.execute(
        text(
            "INSERT INTO public.station_reading "
            "(id, station_id, station_reading_type_id, time_stamp, station_reading) "
            "VALUES (:id, :station_id, :type_id, CAST(:at AS timestamptz), CAST(:value AS float8))"
        ),
        {"id": reading_id, "station_id": station_id, "type_id": type_id, "at": at, "value": value},
    )


def refresh_daily_maxima(connection: Connection) -> None:
    """Bring `daily_maximum` up to date with inserted readings, in the test's transaction."""
    while connection.execute(text("SELECT public.add_next_daily_maximums()")).scalar_one():
        pass


def view_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == LOGGER and record.levelno == logging.WARNING
    ]


# Stations


def test_lists_one_station_per_reference_in_order(
    read_model: SqlStationReadModel, caplog: pytest.LogCaptureFixture
) -> None:
    stations = read_model.list_stations()

    assert [s.reference for s in stations] == [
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
    assert [s.label for s in stations if s.reference == "T1004"] == ["Kingsmead (first)"]
    assert view_warnings(caplog) == ["Station reference 'T1004' is shared by 2 rows; using id 4"]


def test_lists_a_station_with_no_measures(read_model: SqlStationReadModel) -> None:
    [quiet_pool] = [s for s in read_model.list_stations() if s.reference == "T1006"]

    assert quiet_pool.measures == ()
    assert read_model.get_station("T1006").measures == ()


def test_the_list_matches_the_hand_written_seed(read_model: SqlStationReadModel) -> None:
    assert read_model.list_stations() == [station.summary() for station in STATIONS]


def test_the_searchable_stations_match_the_hand_written_seed(
    read_model: SqlStationReadModel, caplog: pytest.LogCaptureFixture
) -> None:
    assert read_model.list_searchable_stations() == [station.searchable() for station in STATIONS]
    # The same duplicate reference rule, and the same warning, as the list.
    assert view_warnings(caplog) == ["Station reference 'T1004' is shared by 2 rows; using id 4"]


def test_gets_the_complete_station_field_for_field(read_model: SqlStationReadModel) -> None:
    assert read_model.get_station("T1001") == T1001


def test_sentinels_become_none(read_model: SqlStationReadModel) -> None:
    ashford = read_model.get_station("T1002")
    hollow_lane = read_model.get_station("T1003")

    assert ashford.typical_range is None
    assert ashford.location is not None
    assert hollow_lane.location is None
    assert hollow_lane.typical_range is not None


def test_a_duplicated_reference_resolves_to_the_lowest_id(
    read_model: SqlStationReadModel,
) -> None:
    kingsmead = read_model.get_station("T1004")

    assert kingsmead.label == "Kingsmead (first)"
    assert [m.id for m in kingsmead.measures] == ["T1004-level-stage-i-15_min-mASD"]


def test_every_summary_matches_its_detail(read_model: SqlStationReadModel) -> None:
    for summary in read_model.list_stations():
        assert read_model.get_station(summary.reference).summary() == summary


@pytest.mark.parametrize("reference", ["T9999", "t1001", "T1001 ", "", "T1001\x00", "\x00"])
def test_an_unknown_or_inexact_reference_is_not_found(
    read_model: SqlStationReadModel, reference: str
) -> None:
    with pytest.raises(StationNotFoundError) as caught:
        read_model.get_station(reference)

    assert caught.value.reference == reference


def test_an_invalid_typical_range_is_listed_as_none(
    connection: Connection,
    writable_read_model: SqlStationReadModel,
    caplog: pytest.LogCaptureFixture,
) -> None:
    insert_station(connection, 7001, typical_range_low=2.0, typical_range_high=1.0)

    [inserted] = [s for s in writable_read_model.list_stations() if s.reference == "X7001"]

    assert writable_read_model.get_station("X7001").typical_range is None
    assert inserted.label == "Inserted 7001"
    assert "Station 'X7001' has an invalid typical range; treating it as missing" in (
        view_warnings(caplog)
    )


def test_a_station_with_a_blank_label_is_absent(
    connection: Connection,
    writable_read_model: SqlStationReadModel,
    caplog: pytest.LogCaptureFixture,
) -> None:
    insert_station(connection, 7002, label="  ")

    assert "X7002" not in [s.reference for s in writable_read_model.list_stations()]
    with pytest.raises(StationNotFoundError):
        writable_read_model.get_station("X7002")
    assert "Skipping station id 7002: it has no usable reference or label" in view_warnings(caplog)


def test_a_duplicate_measure_row_is_one_measure(
    connection: Connection,
    writable_read_model: SqlStationReadModel,
    caplog: pytest.LogCaptureFixture,
) -> None:
    insert_type(connection, 7101, 1, LEVEL_101)

    detail = writable_read_model.get_station("T1001")

    assert detail == T1001
    assert (
        f"Station 'T1001' has more than one reading type for measure {LEVEL_101!r}; using the first"
    ) in view_warnings(caplog)


def test_queries_succeed_in_read_only_transactions(
    read_only_session_factory: sessionmaker[Session],
) -> None:
    """The API's factory makes every transaction read-only, so a write would be rejected."""
    with read_only_session_factory() as session:
        assert session.execute(text("SHOW transaction_read_only")).scalar_one() == "on"

    read_model = SqlStationReadModel(read_only_session_factory)

    assert read_model.list_stations()
    assert read_model.daily_max_readings("T1001", None, DEC_1, DEC_3)


# Daily maxima


def test_daily_maxima_for_one_measure(read_model: SqlStationReadModel) -> None:
    # Covers midnight, duplicates (1004, 1005), disagreeing station ids (1007), and the
    # readings with no timestamp (1009) or no reading type (1010).
    assert read_model.daily_max_readings("T1001", LEVEL_101, DEC_1, DEC_3) == [
        DailyReading(DEC_1, LEVEL_101, 0.90),
        DailyReading(DEC_2, LEVEL_101, 0.40),
    ]


def test_a_reading_whose_station_ids_disagree_counts_for_neither(
    read_model: SqlStationReadModel,
) -> None:
    assert read_model.daily_max_readings("T1002", None, DEC_1, DEC_3) == [
        DailyReading(DEC_1, LEVEL_201, 1.10)
    ]


def test_each_measure_has_its_own_maximum(read_model: SqlStationReadModel) -> None:
    assert read_model.daily_max_readings("T1001", None, DEC_1, DEC_1) == [
        DailyReading(DEC_1, FLOW_102, 12.50),
        DailyReading(DEC_1, LEVEL_101, 0.90),
    ]


def test_the_range_is_inclusive(read_model: SqlStationReadModel) -> None:
    assert read_model.daily_max_readings("T1001", LEVEL_101, DEC_2, DEC_2) == [
        DailyReading(DEC_2, LEVEL_101, 0.40)
    ]


@pytest.mark.parametrize(("reference", "measure_id"), [("T1001", None), ("T1001", LEVEL_101)])
def test_no_readings_in_range_is_empty(
    read_model: SqlStationReadModel, reference: str, measure_id: str | None
) -> None:
    assert read_model.daily_max_readings(reference, measure_id, DEC_3, date(2026, 12, 31)) == []


def test_a_station_with_no_measures_has_no_readings(read_model: SqlStationReadModel) -> None:
    assert read_model.daily_max_readings("T1006", None, DEC_1, DEC_3) == []


def test_another_stations_measure_is_not_found(read_model: SqlStationReadModel) -> None:
    with pytest.raises(MeasureNotFoundError) as caught:
        read_model.daily_max_readings("T1002", LEVEL_101, DEC_1, DEC_3)

    assert (caught.value.station_reference, caught.value.measure_id) == ("T1002", LEVEL_101)


@pytest.mark.parametrize("reference", ["T9999", "T1001\x00"])
def test_an_unknown_reference_has_no_readings(
    read_model: SqlStationReadModel, reference: str
) -> None:
    with pytest.raises(StationNotFoundError):
        read_model.daily_max_readings(reference, None, DEC_1, DEC_3)


def test_start_after_end_raises(read_model: SqlStationReadModel) -> None:
    with pytest.raises(ValueError, match="start must not be after end"):
        read_model.daily_max_readings("T1001", None, DEC_2, DEC_1)


@pytest.fixture
def auckland_engine(test_database_url: URL) -> Iterator[Engine]:
    """An engine whose sessions use a time zone far from UTC (UTC+13 in December)."""
    engine = create_engine(
        test_database_url, connect_args={"options": "-c TimeZone=Pacific/Auckland"}
    )
    yield engine
    engine.dispose()


def test_days_are_utc_whatever_the_session_time_zone(auckland_engine: Engine) -> None:
    factory = make_session_factory(auckland_engine)
    with factory() as session:
        assert session.execute(text("SHOW TimeZone")).scalar_one() == "Pacific/Auckland"

    read_model = SqlStationReadModel(factory)

    assert read_model.daily_max_readings("T1001", LEVEL_101, DEC_1, DEC_3) == [
        DailyReading(DEC_1, LEVEL_101, 0.90),
        DailyReading(DEC_2, LEVEL_101, 0.40),
    ]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinite_readings_are_ignored(
    connection: Connection, writable_read_model: SqlStationReadModel, value: str
) -> None:
    insert_reading(connection, 7201, 101, "2026-12-01 10:00:00+00", value)
    refresh_daily_maxima(connection)

    assert writable_read_model.daily_max_readings("T1001", LEVEL_101, DEC_1, DEC_1) == [
        DailyReading(DEC_1, LEVEL_101, 0.90)
    ]


def test_a_reading_on_a_duplicate_type_row_counts_for_the_measure(
    connection: Connection, writable_read_model: SqlStationReadModel
) -> None:
    insert_type(connection, 7101, 1, LEVEL_101)
    insert_reading(connection, 7202, 7101, "2026-12-02 08:00:00+00", "0.70")
    refresh_daily_maxima(connection)

    assert writable_read_model.daily_max_readings("T1001", LEVEL_101, DEC_1, DEC_3) == [
        DailyReading(DEC_1, LEVEL_101, 0.90),
        DailyReading(DEC_2, LEVEL_101, 0.70),
    ]


def test_a_duplicate_stations_readings_are_not_counted(
    connection: Connection, writable_read_model: SqlStationReadModel
) -> None:
    # Station 5 shares T1004 with station 4; here it also carries station 4's measure id.
    measure = "T1004-level-stage-i-15_min-mASD"
    insert_type(connection, 7104, 5, measure)
    insert_reading(connection, 7205, 7104, "2026-12-01 10:00:00+00", "9.0", station_id=5)
    insert_reading(connection, 7206, 401, "2026-12-01 11:00:00+00", "0.5", station_id=4)
    refresh_daily_maxima(connection)

    assert writable_read_model.daily_max_readings("T1004", None, DEC_1, DEC_1) == [
        DailyReading(DEC_1, measure, 0.5)
    ]


def test_measure_ids_are_ordered_by_code_point_whatever_the_collation(
    connection: Connection, writable_read_model: SqlStationReadModel
) -> None:
    """Python, the fake and the station mapping sort by code point; the SQL must agree.

    The column is switched to an ICU collation, in which "_" sorts before "-", so the test
    fails on any server if the query orders by the column's own collation.
    """
    has_icu = connection.execute(
        text("SELECT EXISTS (SELECT FROM pg_collation WHERE collname = 'und-x-icu')")
    ).scalar_one()
    if not has_icu:
        pytest.skip("this PostgreSQL build has no ICU collations")
    connection.execute(
        text(
            "ALTER TABLE public.station_reading_type "
            'ALTER COLUMN measure TYPE varchar(255) COLLATE "und-x-icu"'
        )
    )
    for offset, measure in enumerate(["T1001-a_x", "T1001-a-y"]):
        insert_type(connection, 7105 + offset, 1, measure)
        insert_reading(connection, 7207 + offset, 7105 + offset, "2026-12-01 10:00:00+00", "0.1")
    refresh_daily_maxima(connection)

    readings = writable_read_model.daily_max_readings("T1001", None, DEC_1, DEC_1)
    station = writable_read_model.get_station("T1001")

    expected = ["T1001-a-y", "T1001-a_x", FLOW_102, LEVEL_101]
    assert [reading.measure_id for reading in readings] == expected
    assert [measure.id for measure in station.measures] == expected


# Optional: performance guards


def test_the_daily_query_reads_only_the_small_table(connection: Connection) -> None:
    connection.execute(text("SET LOCAL enable_seqscan = off"))
    explain = text("EXPLAIN " + DAILY_MAX_SQL).bindparams(bindparam("measure_ids", expanding=True))
    plan = "\n".join(
        connection.execute(
            explain,
            {"station_id": 1, "measure_ids": [LEVEL_101], "start": DEC_1, "end": DEC_3},
        ).scalars()
    )

    assert "daily_maximum_pkey" in plan, plan
    # \b doesn't match before "_", so station_reading_type is allowed.
    assert not re.search(r"\bstation_reading\b", plan), plan


class _StatementCounter:
    """Collects the statements a connection runs, leaving out the test's own savepoints."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def __call__(self, *args: Any) -> None:
        # before_cursor_execute(conn, cursor, statement, parameters, context, executemany)
        statement: str = args[2]
        if not SAVEPOINT_COMMAND.match(statement):
            self.statements.append(statement)


def test_the_list_is_one_query_however_many_stations(
    engine: Engine, connection: Connection, writable_read_model: SqlStationReadModel
) -> None:
    counter = _StatementCounter()
    event.listen(engine, "before_cursor_execute", counter)
    try:
        before = writable_read_model.list_stations()
        count_before = len(counter.statements)

        for offset in range(20):
            insert_station(connection, 7300 + offset)
            insert_type(connection, 7400 + offset, 7300 + offset, f"X{7300 + offset}-level")
        counter.statements.clear()
        after = writable_read_model.list_stations()
        count_after = len(counter.statements)
    finally:
        event.remove(engine, "before_cursor_execute", counter)

    assert len(after) == len(before) + 20
    assert count_before == count_after == 1


def test_the_searchable_stations_are_one_query(
    engine: Engine, writable_read_model: SqlStationReadModel
) -> None:
    counter = _StatementCounter()
    event.listen(engine, "before_cursor_execute", counter)
    try:
        writable_read_model.list_searchable_stations()
    finally:
        event.remove(engine, "before_cursor_execute", counter)

    assert len(counter.statements) == 1


def test_a_full_connection_pool_is_unavailable_not_a_crash(test_settings: Settings) -> None:
    # One pooled connection, already taken: the next checkout gives up after 0.1 s.
    engine = create_engine(
        test_settings.database_url.get_secret_value(),
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.1,
    )
    read_model = SqlStationReadModel(make_session_factory(engine))
    try:
        with engine.connect(), pytest.raises(ReadModelUnavailableError) as excinfo:
            read_model.list_stations()
    finally:
        engine.dispose()

    assert isinstance(excinfo.value.__cause__, PoolTimeoutError)
