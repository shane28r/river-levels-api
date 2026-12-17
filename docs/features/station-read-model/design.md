# Design: Station Read Model

**Feature:** `station-read-model`
**Stage:** 2 of 3 (Design). Approved 2026-12-17.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-17

## 1. Overview

This feature adds a `river_levels.views` package: the read side of the light CQRS split in `docs/OVERVIEW.md`. It holds:

- **DTOs** (`StationSummary`, `MeasureSummary`, `StationDetail`), immutable and framework-free, built from the domain value objects
- **the port** `StationReadModel`, an abstract base class with the three queries
- **the mapping** from database rows to DTOs: sentinels, invalid values, duplicate references and duplicate measures. This is pure Python and unit-tested without a database
- **the PostgreSQL implementation** `SqlStationReadModel`: two SQL statements, run through the read-only session factory from feature 2

An in-memory `FakeStationReadModel` lives in `tests/fakes.py` for features 4 and 5.

### Design principles

1. **SQL does the set work, Python does the judgement.** Joins, filters and the daily `max()` run in PostgreSQL. Deciding what a sentinel means, which duplicate wins and what to log happens in a pure function that unit tests can cover line by line.
2. **One mapping path.** The list and the single-station lookup run the same statement (one with a `WHERE`) and the same mapping, and each summary is derived from its detail. They can't disagree (Req 2.5).
3. **Bad rows degrade, never fail.** A bad field becomes `None`, a bad row is skipped, and each case logs a warning (Req 5).
4. **No ORM.** The read side uses SQLAlchemy Core `text()` with bound parameters. The SQL reads like the dump it runs against, and no mapping onto domain classes is needed (OVERVIEW 3.2, CQRS row).
5. **Nothing about HTTP.** No Pydantic, FastAPI or query-parameter defaults. Features 4 and 5 own those.

---

## 2. Components

```mermaid
graph TD
  subgraph entrypoints["entrypoints (features 4 and 5)"]
    ROUTES[api/routes/stations.py<br/>api/routes/readings.py]
  end
  subgraph views["river_levels.views (this feature)"]
    PORT[port.py<br/>StationReadModel ABC]
    DTO[dtos.py<br/>StationSummary, MeasureSummary, StationDetail]
    MAP[mapping.py<br/>rows to DTOs, pure]
    SQL[sql.py<br/>SqlStationReadModel]
  end
  subgraph adapters
    DB[database.py<br/>make_session_factory]
  end
  subgraph domain
    VO[model.py<br/>Location, TypicalRange, Measure, DailyReading]
    EXC[exceptions.py<br/>StationNotFoundError, MeasureNotFoundError]
  end
  FAKE[tests/fakes.py<br/>FakeStationReadModel]

  ROUTES --> PORT
  ROUTES -. "builds with the session factory (composition)" .-> SQL
  SQL --> PORT
  SQL --> MAP
  MAP --> DTO
  PORT --> DTO
  DTO --> VO
  SQL --> EXC
  FAKE --> PORT
  ROUTES -. "app lifespan" .-> DB
```

### Files

| File | Contents | Imports |
|---|---|---|
| `src/river_levels/views/__init__.py` | Re-exports the DTOs, the port and `SqlStationReadModel` | |
| `src/river_levels/views/dtos.py` | `MeasureSummary`, `StationSummary`, `StationDetail` | domain only |
| `src/river_levels/views/port.py` | `StationReadModel` | domain, `dtos` |
| `src/river_levels/views/mapping.py` | `StationRow`, `MeasureRow`, `stations_from_rows()` and helpers | domain, `dtos`, `logging` |
| `src/river_levels/views/sql.py` | The two SQL statements and `SqlStationReadModel` | SQLAlchemy, domain, the other view modules |
| `tests/fakes.py` | `FakeStationReadModel` | `views`, domain |
| `tests/unit/views/test_dtos.py`, `test_mapping.py`, `test_fake.py` | Unit tests | |
| `tests/integration/views/test_sql_read_model.py` | Integration tests against the seed | |
| `tests/integration/views/test_read_model_agreement.py` | Fake and SQL agree (optional *) | |

### Why a `views` package, and not `adapters/` or `service_layer/`

OVERVIEW section 4 already names `views.py` as the read side. It becomes a package because it has four parts. It can't go in `service_layer/`: that layer and `adapters/` are independent siblings in the import-linter contract, so the SQL implementation couldn't import a port that lived there. Putting it in `adapters/` would work, but it would hide the CQRS split that the project means to show.

### Import-linter changes (Req 6.5, 8.3)

```toml
[[tool.importlinter.contracts]]
name = "Layered architecture"
type = "layers"
layers = [
    "river_levels.entrypoints",
    "river_levels.service_layer | river_levels.adapters | river_levels.views",
    "river_levels.domain",
]

[[tool.importlinter.contracts]]
name = "Read model DTOs, port and mapping are framework-free"
type = "forbidden"
source_modules = [
    "river_levels.views.dtos",
    "river_levels.views.port",
    "river_levels.views.mapping",
]
forbidden_modules = ["sqlalchemy", "psycopg", "fastapi", "pydantic", "river_levels.config"]
```

- `views` sits beside `adapters` and `service_layer`, independent of both. It needs nothing from `adapters`, because `SqlStationReadModel` receives a `sessionmaker` and doesn't build one.
- The domain can't import `views`, because `views` is a higher layer.
- The existing contract "Entrypoints reach the database only through adapters" is renamed "...through adapters or views". Its rule doesn't change: entrypoints may not import `sqlalchemy` or `psycopg` directly.
- `views/__init__.py` re-exports `SqlStationReadModel`, which imports SQLAlchemy. So importing the DTOs from `river_levels.views` pulls in SQLAlchemy indirectly. That's fine for the entrypoints (indirect imports are allowed). The framework-free contract is on the three modules themselves.

---

## 3. Data model

### 3.1 DTOs (`views/dtos.py`)

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class MeasureSummary:
    id: str
    parameter: str
    qualifier: str | None = None

    @classmethod
    def from_measure(cls, measure: Measure) -> "MeasureSummary": ...


@dataclass(frozen=True, slots=True, kw_only=True)
class StationSummary:
    reference: str
    label: str
    location: Location | None = None
    measures: tuple[MeasureSummary, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class StationDetail:
    reference: str
    label: str
    town: str | None = None
    river_name: str | None = None
    ea_area: str | None = None
    ea_region: str | None = None
    location: Location | None = None
    typical_range: TypicalRange | None = None
    measures: tuple[Measure, ...] = ()

    def summary(self) -> StationSummary: ...
```

- **Checks (Req 6.2).** `__post_init__` rejects a blank `reference` or `label`, coerces `measures` to a tuple, and rejects two measures with the same id. A failed check raises `InvalidDomainValueError`, so callers deal with one error type for any invalid value. The blank-text check reuses the rule in `domain/model.py`. That helper is private, so this feature makes it public as `require_text` in the domain module, which is a one-line change that keeps the rule in one place. Its optional-text partner becomes public too, as `require_optional_text`, so a DTO rejects a blank town or qualifier just as the domain `Station` and `Measure` do (code review, 2026-12-17). The fake can then never hold a value the SQL read model would have turned into `None`.
- **Equality.** These are values: frozen dataclasses with the default field-wise equality. Tests compare whole DTOs.
- **Measure order.** Measures are sorted by measure id in both DTOs. `StationDetail.summary()` keeps that order, which gives Req 2.5.
- **No `level_status` method.** Latest reading and status are later work (PORT_PLAN section 7). When they come they become DTO fields filled by the query, and the DTO can call `TypicalRange.classify`.

### 3.2 Rows (`views/mapping.py`)

The SQL returns one flat row per station and measure pair. The mapping takes plain values, not SQLAlchemy `Row`s, so it can be tested with literals:

```python
@dataclass(frozen=True, slots=True)
class MeasureRow:
    id: int                      # station_reading_type.id
    measure: str | None
    parameter: str | None
    qualifier: str | None
    datum_type: str | None
    period: int                  # NOT NULL in the schema
    unit_name: str | None
    value_type: str | None

@dataclass(frozen=True, slots=True)
class StationRow:
    id: int                      # station.id
    station_reference: str | None
    label: str | None
    town: str | None
    river_name: str | None
    ea_area_name: str | None
    ea_region_name: str | None
    lat: float
    lon: float
    typical_range_low: float
    typical_range_high: float
    measure: MeasureRow | None   # None when the left join found no measures

def stations_from_rows(rows: Iterable[StationRow]) -> list[StationDetail]: ...
```

### 3.3 The port (`views/port.py`)

```python
class StationReadModel(abc.ABC):
    @abc.abstractmethod
    def list_stations(self) -> Sequence[StationSummary]:
        """Every station, one per reference, ordered by reference."""

    @abc.abstractmethod
    def get_station(self, reference: str) -> StationDetail:
        """Raises StationNotFoundError."""

    @abc.abstractmethod
    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> Sequence[DailyReading]:
        """Inclusive UTC days, ordered by day then measure id.
        Raises ValueError if start > end, StationNotFoundError, MeasureNotFoundError."""
```

An ABC rather than a `Protocol`, as in the book's `AbstractRepository`: the fake inherits from it, so mypy and the runtime both reject a fake that misses a method.

`start > end` raises a plain `ValueError`. Feature 5 validates the range before it calls, so reaching this means a programming error, not bad input.

---

## 4. Mapping rules (`stations_from_rows`)

The input rows are ordered by `station_reference`, then `station.id`, then measure id, then `station_reading_type.id` (section 5.1). One pass:

```mermaid
flowchart TD
  R[rows] --> G[group by station.id]
  G --> V{reference and label<br/>non-blank?}
  V -- no --> SKIP[skip station<br/>warn with station.id]
  V -- yes --> D{reference already<br/>seen?}
  D -- yes --> DUP[skip station, count it]
  D -- no --> F[map fields]
  F --> TR[typical range]
  F --> LOC[location]
  F --> TXT[optional text]
  F --> M[measures]
  M --> MV{measure id and<br/>parameter non-blank?}
  MV -- no --> MSKIP[skip measure<br/>warn with type id]
  MV -- yes --> MD{measure id<br/>already seen here?}
  MD -- yes --> MDUP[skip, warn]
  MD -- no --> MOK[Measure]
  DUP --> W[after the pass: one warning per<br/>reference shared by more than one row]
```

| Rule | Behaviour | Req |
|---|---|---|
| Duplicate reference | The first station row seen for a reference wins. Rows are ordered by `id`, so that is the lowest id. Later rows and their measures are dropped. After the pass, one warning per shared reference: `Station reference %r is shared by %d rows; using id %d` | 1.5, 2.4, 4.1, 4.2 |
| Null or blank reference or label | Station skipped, warning with `station.id`. This check runs **before** the duplicate check, so a blank-label row with the lowest id doesn't hide a valid one with the same reference | 5.6 |
| Typical range | `None` if either bound is exactly `-1.0`. Otherwise `TypicalRange(low=..., high=...)`. If that raises `InvalidDomainValueError` (low not below high, not finite), `None` and a warning with the reference | 5.1, 5.3 |
| Location | `None` if either coordinate is exactly `0.0`. Otherwise `Location(...)`, or `None` and a warning if it raises | 5.2, 5.4 |
| Optional text | `None` if null, empty or whitespace only. Other values are kept as stored, not stripped, as in the domain | 5.5 |
| Period | `None` if `<= 0`, otherwise kept | 5.5 |
| Measure with null or blank `measure` or `parameter` | Skipped, warning with `station_reading_type.id` | 5.7 |
| Duplicate measure id in a station | The first, which has the lowest type id, wins. Warning with the reference and measure id | 4.3 |
| Any other `InvalidDomainValueError` building a DTO | The station is skipped with a warning. This is a safety net for rules added to the domain later, so that one row can't fail the list | 5.8 |

Warnings go to `logging.getLogger("river_levels.views")`. They name station ids, references and measure ids, never values from settings.

Logging on every call could be noisy, because the same bad rows come back each time. That's acceptable at `WARNING` until the API has real traffic. Rate-limiting the warnings is left for later.

---

## 5. SQL (`views/sql.py`)

### 5.1 Stations: one statement for both the list and the lookup

```sql
SELECT s.id, s.station_reference, s.label, s.town, s.river_name,
       s.ea_area_name, s.ea_region_name, s.lat, s.lon,
       s.typical_range_low, s.typical_range_high,
       t.id AS type_id, t.measure, t.parameter, t.qualifier, t.datum_type,
       t.period, t.unit_name, t.value_type
FROM public.station AS s
LEFT JOIN public.station_reading_type AS t ON t.station_id = s.id
{where}
ORDER BY s.station_reference, s.id, t.measure, t.id
```

- `{where}` is empty for `list_stations()`, and `WHERE s.station_reference = :reference` for `get_station()`. These are two constant strings, not string formatting at run time. The reference is always a bound parameter.
- **One round trip** whatever the number of stations (Req 1.4). Java ran one query per station.
- **Left join**, so T1006 appears with a single row whose `type_id` is null (Req 1.3).
- Duplicates are resolved in Python, not with `DISTINCT ON`. Python can then log every skipped row by id, and the rule can be unit-tested. The cost is a few extra rows: the dump has about 5,000 stations and two or three measures each.
- `ORDER BY s.station_reference` sorts with the database collation. The list is then re-sorted in Python by reference, with plain string order, so the fake and the SQL read model agree exactly (Req 1.6).
- Exact match (Req 2.3): `=` on `varchar` compares case and trailing spaces exactly.
- Tables are schema-qualified, because the dump sets `search_path` to empty for its own session and a future role might too.

`list_stations()` returns `[detail.summary() for detail in details]`. `get_station()` returns the single detail, or raises `StationNotFoundError(reference)` if the mapping produced none. That covers a reference that exists only on rows the mapping skipped.

### 5.2 Daily maximum per measure

```sql
SELECT (r.time_stamp AT TIME ZONE 'UTC')::date AS day,
       t.measure                               AS measure_id,
       max(r.station_reading)                  AS max_value
FROM public.station_reading AS r
JOIN public.station_reading_type AS t ON t.id = r.station_reading_type_id
WHERE r.station_id = :station_id          -- uses station_reading_station_id_index
  AND t.station_id = :station_id          -- both ids must agree (Req 3.5)
  AND t.measure IN :measure_ids
  AND r.time_stamp >= :from_ts
  AND r.time_stamp <  :to_ts
  AND r.station_reading NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8)
GROUP BY (r.time_stamp AT TIME ZONE 'UTC')::date, t.measure
ORDER BY day, t.measure COLLATE "C"
```

`GROUP BY` repeats the day expression rather than naming the `day` alias, because in `GROUP BY` a bare name means an input column first: a `day` column added to either table later would silently change the grouping. `ORDER BY` prefers output names, so `day` is safe there. (Code review, 2026-12-17.)

`daily_max_readings` runs in one session:

1. Run `check_date_range(start, end)` from `port.py`, shared with the fake: `ValueError` if `start > end` (Req 3.12), or if either is a `datetime`, whose time of day would otherwise be dropped silently. No query runs first.
2. Run the station statement for the reference and map it. If no station results, raise `StationNotFoundError` (Req 3.10).
3. If `measure_id` is given and isn't in `detail.measures`, raise `detail`'s `MeasureNotFoundError` (Req 3.11). The measure ids to query are either that one or every measure of the station. If the station has no measures, return `[]` without querying.
4. Run the statement above with `station_id` set to the canonical (lowest) id from step 2, `from_ts = datetime.combine(start, time.min, UTC)` and `to_ts = datetime.combine(end + 1 day, time.min, UTC)`.
5. Map each row to `DailyReading(day, measure_id, max_value)`.

How each requirement is met:

| Requirement | How |
|---|---|
| 3.2 UTC days whatever the session time zone | `AT TIME ZONE 'UTC'` turns the `timestamptz` into UTC wall time before `::date`. The bounds are UTC-aware Python datetimes, which psycopg sends as `timestamptz`, so the session `TimeZone` setting affects neither |
| 3.2 inclusive range | Half-open `[start 00:00 UTC, end + 1 day 00:00 UTC)`. The bare column comparison can use the future `(station_id, time_stamp)` index (5.4) |
| 3.3, 3.4 per measure, no view | `GROUP BY day, t.measure`. No reference to `max_reading_per_day` |
| 3.5 both station ids agree | Filters on `r.station_id` **and** `t.station_id`. Reading 1007 (`station_id` 2, type 101 of station 1) matches neither T1001 nor T1002 |
| 3.14 no full scan | `r.station_id = :station_id` lets PostgreSQL use `station_reading_station_id_index` (a bitmap index scan over one station's rows) instead of scanning the table. See 5.4 |
| 3.6 null timestamp or type | Inner join drops a null `station_reading_type_id`. The range comparison is never true for a null `time_stamp` |
| 3.7 NaN and infinity | PostgreSQL treats `'NaN' = 'NaN'` as true (unlike IEEE 754), so `NOT IN` excludes it. Without this, `max()` would return NaN, because PostgreSQL sorts NaN above every number |
| 3.8 duplicates | `max()` is unaffected by a repeated value |
| 3.9 ordering, no gaps | `ORDER BY day, t.measure COLLATE "C"`, and no generated series. `"C"` is code point order, which is how Python sorts the station's measures and how the fake sorts its readings. Without it the order follows the database's collation: `en_US.utf8`, the Docker image's default, ignores punctuation, so `T1001-a_x` would come before `T1001-a-y` and the fake would disagree with PostgreSQL (code review, 2026-12-17) |
| 4.1 duplicate references | Only the canonical station id is queried. The other station's readings are not included |
| 4.3 duplicate measure rows | Grouping by the `measure` text, not the type id, merges readings stored against either duplicate type row of this station. That's one series, so this is the expected answer |

`IN :measure_ids` uses `bindparam("measure_ids", expanding=True)`.

### 5.4 Performance of the daily query (Shane, 2026-12-17)

The table grows by roughly 175 million rows a year (about 5,000 stations reporting every 15 minutes), and its only index is on `station_id`. Filtering only on the reading type would scan the whole table on every request.

- **Now:** the `r.station_id` filter narrows the work to one station's readings through the existing index. That's about 35,000 rows a year per measure. The time range is then checked row by row, so the cost grows with the station's total history, not with the range asked for. Expect tens to a few hundred milliseconds per call, more when the pages aren't cached.
- **Next, by hand (not in this feature):** `CREATE INDEX CONCURRENTLY station_reading_station_id_time_stamp_index ON public.station_reading (station_id, time_stamp) INCLUDE (station_reading_type_id, station_reading);`. This makes the cost depend on the range alone and lets the query read only the index. `CONCURRENTLY` doesn't block the Java ingestor's inserts, and Hibernate's `ddl-auto: update` leaves extra indexes alone. The README gives the command. PORT_PLAN section 4 lists it with the Alembic work, so the baseline picks it up.
- **Checking it:** the README gives an `EXPLAIN (ANALYZE, BUFFERS)` command to confirm an index scan on the real database. The integration tests can't prove speed on seven readings, so the optional query-plan test (8.2) only checks that the plan names an index on `station_reading`, with sequential scans disabled for that test.
- **Not done:** a precomputed daily table or materialised view. It would be faster again, but it needs a refresh job and schema ownership. Revisit if the numbers after the index say so.

Steps 2 and 4 run in one read-only transaction. Under PostgreSQL's default `READ COMMITTED`, the readings could include rows the ingestor commits between the two statements. For a daily maximum that is harmless, so the stricter isolation level isn't worth it.

### 5.3 Sessions

```python
class SqlStationReadModel(StationReadModel):
    def __init__(self, session_factory: sessionmaker[Session]) -> None: ...
```

Each public method opens `with self._session_factory() as session:`, runs its statements and lets the context manager close the session. Nothing is committed. The app's factory is read-only (feature 2), so a write would fail in PostgreSQL (Req 6.6).

Wiring into `create_app` belongs to feature 4, which adds the first route that needs it. This feature doesn't touch `app.py`.

---

## 6. The fake (`tests/fakes.py`)

```python
class FakeStationReadModel(StationReadModel):
    def __init__(
        self,
        stations: Iterable[StationDetail] = (),
        readings: Iterable[DailyReading] = (),
    ) -> None: ...
```

- Stations are kept by reference. Building the fake with two stations that share a reference raises `ValueError`, because the fake models the result after duplicates are resolved.
- `list_stations()` returns summaries sorted by reference. `get_station()` raises `StationNotFoundError`.
- Building the fake with two readings for one measure on one day raises `ValueError`, because the daily `max()` can never return that.
- `daily_max_readings()` applies the same checks in the same order (`check_date_range`, station, measure), keeps the readings whose `measure_id` belongs to the station and whose day is in `[start, end]`, and sorts by day and measure id.
- Readings are given as already-computed daily maxima. The fake doesn't model raw readings, NaN or time zones; those are SQL concerns and the integration tests cover them.

It goes in `tests/` rather than `src/`, as the OVERVIEW testing rules say ("Fakes live in `tests/`"). Features 4 and 5 import it as `tests.fakes`.

---

## 7. Error handling

| Situation | Result |
|---|---|
| Unknown reference | `StationNotFoundError(reference)`, from `get_station` and `daily_max_readings` |
| Unknown measure for a known station | `MeasureNotFoundError(reference, measure_id)` |
| `start > end` | `ValueError`, before touching the database |
| Bad field in a row | Field becomes `None`, warning (section 4) |
| Bad row | Row skipped, warning (section 4) |
| Database unreachable or SQL error | SQLAlchemy's exception propagates. Feature 4 maps it to a 503 or 500. The read model doesn't catch it or retry |

---

## 8. Testing strategy

### 8.1 Unit tests (`make test`, no database)

- **`test_dtos.py`:** blank reference or label rejected; measures coerced to a tuple; duplicate measure ids rejected; `summary()` keeps reference, label, location and measure order; `MeasureSummary.from_measure`.
- **`test_mapping.py`:** a builder makes `StationRow`s with good defaults and overrides one field per test. It covers each row in the section 4 table, including:
  - `-1` on one bound only gives `None`; `-1` on both gives `None`; `low == high` and `low > high` give `None` with a warning; a NaN bound gives `None`
  - `0.0` on lat only or lon only gives `None`; latitude 91 gives `None` with a warning
  - `""` and `"  "` become `None` in each optional text field; `period` of 0 and -900 become `None`
  - a blank label on the lowest id doesn't hide a valid duplicate
  - duplicate references: lowest id wins, one warning that names the count
  - duplicate measure id in one station: lowest type id wins, warning
  - no measures (a `measure=None` row) gives an empty tuple
  - warnings checked with `caplog`, by logger name and level
- **`test_fake.py`:** the fake's ordering, not-found errors, date filter, and the `ValueError` for `start > end`.
- **`SqlStationReadModel` without a database:** `start > end` raises before the session factory is called (a factory that fails the test if called). This keeps a little of `sql.py` in the unit coverage.

Hypothesis is not used. The mapping's rules are a short list of cases, and the examples above state them more clearly than generated input would.

### 8.2 Integration tests (`make test-integration`)

In `tests/integration/views/`, using feature 2's fixtures.

Seed-only tests use `SqlStationReadModel(read_only_session_factory)`, which also proves the queries run in read-only transactions. Tests that add rows (Req 7.3) build the read model on a session factory bound to the test's rolled-back `connection`:

```python
sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
```

They insert with explicit ids above the seed's ranges, through `connection.execute(text(...))`.

| Test | Expectation |
|---|---|
| list contents | References `T1001, T1002, T1003, T1004, T1006`, in that order. T1004 once, labelled "Kingsmead (first)". Warning for T1004 |
| T1001 detail | Equal to a hand-built `StationDetail`, with measures 101 (level) and 102 (flow) and every field |
| sentinels | T1002 `typical_range is None`, location present. T1003 `location is None`, range present |
| T1006 | Listed with `measures == ()`. `get_station` works |
| summary matches detail | For every listed station, `get_station(ref).summary() == summary` |
| unknown reference | `StationNotFoundError` from `get_station` and `daily_max_readings` |
| daily maxima, measure 101, 1 to 3 Dec | `[(1 Dec, 0.90), (2 Dec, 0.40)]`, nothing on 3 Dec. This covers midnight, duplicates (1004 and 1005), disagreeing station ids (1007), and the null timestamp and null type (1009, 1010) |
| disagreeing ids, other side | T1002's daily maxima for 1 to 3 Dec are only reading 1008's 1.10 on 1 Dec; 1007 doesn't appear under T1002 either |
| all measures, 1 Dec | Level 0.90 **and** flow 12.50 as separate items, ordered by measure id |
| inclusive range | `start == end == 2 Dec` gives just 0.40 |
| unknown measure | `MeasureNotFoundError` for T1002 with measure 101's id (it belongs to T1001) |
| no readings in range | `[]` |
| non-UTC session (Req 7.2) | Read model on an engine created with `connect_args={"options": "-c TimeZone=Pacific/Auckland"}`. Same two maxima as above |
| inserted: NaN and infinity | A NaN and a `+Infinity` reading for measure 101 on 1 Dec. The maximum is still 0.90 |
| inserted: invalid range, blank label | A station with `low=2, high=1` is listed with `typical_range None`. A blank-label station is absent. Both log warnings |
| inserted: duplicate measure | A second type row with measure 101's id on station 1. Detail has it once. A reading on the duplicate row counts towards measure 101's daily maximum |
| uses an index (optional *) | With `SET LOCAL enable_seqscan = off` on the test connection, `EXPLAIN` of the daily statement names an index on `station_reading`. This guards against a later edit dropping the `r.station_id` filter |
| one query for the list (optional *) | A SQLAlchemy `before_cursor_execute` listener on the test engine counts the statements in `list_stations()`. Exactly one, with or without extra inserted stations |
| agreement (optional *) | A `FakeStationReadModel` built from hand-written DTOs that match `seed.sql` gives the same results as the SQL read model for the list, each detail and the daily cases above. Parametrised over both implementations |

### 8.3 Coverage

The gate stays as feature 2 left it: 90% overall from `make test`, and 100% for the domain. `sql.py` is mostly covered only by the integration job. It is kept thin (two statements, a few lines of glue) so that its unit-uncovered lines don't push the total under 90%. All the branching is in `mapping.py`, which unit tests cover fully. If the total does fall under 90%, the fallback is to combine coverage from both CI jobs. That would be a `ci.yml` change for Shane to copy, and the tasks would say so.

---

## 9. Documentation

- **README:** a short "Read model" paragraph pointing at `river_levels.views`, the import-linter change, and a "Performance" note with the recommended index command and the `EXPLAIN` check (5.4).
- **`db/seed.sql`:** comments only. Reading 1007's comment says it is left out because its station ids disagree, and the expected maxima line drops 0.60 on 3 Dec. No rows change.
- **`docs/PORT_PLAN.md`:** feature 3's "Layer" line becomes `views/` (a package), section 3's sentinel row says "either bound" and "either coordinate", section 3's "join through the type" row says readings need both station ids to agree, the missing-index row names `(station_id, time_stamp)`, and section 4 lists that index. Feature 4 and 5 briefs gain: "test with `tests.fakes.FakeStationReadModel`; wire `SqlStationReadModel` in the app lifespan" (Req 8.4).
- **ADR 0003, read model:** CQRS views return DTOs, not domain entities; the `views` package as its own layer; skip-and-log for bad rows; readings need both station ids to agree, for the index. It records Shane's decisions and why (Shane chose to include it, 2026-12-17).

No `Makefile`, `ci.yml` or pre-commit changes are expected (Req 8.5).

---

## 10. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| A real typical range bound of exactly `-1.0`, or a real coordinate of exactly `0.0`, is read as missing | Accepted (Req 5.1, 5.2). Exactly `-1.0` mASD is very unlikely, and no UK station sits on latitude 0. A station exactly on longitude 0 would lose its location. Fixed properly when Alembic makes these columns nullable |
| Listing every station on each call | About 5,000 rows, a few milliseconds. Feature 4 adds HTTP caching, and pagination is later work |
| Warnings repeat on every call | Accepted for now (section 4) |
| Daily query cost grows with a station's whole history until the `(station_id, time_stamp)` index exists | Uses the existing `station_id` index now. The better index is a hand-run, non-blocking command in the README and on the Alembic list (5.4) |
| A reading whose two station ids disagree is left out | Accepted (Req 3.5). The Java ingestor sets both from the same lookup, so none are expected. A count of such rows can go in a later data-quality check |
| `require_text` and `require_optional_text` becoming public in the domain (Shane agreed, 2026-12-17; the second added in code review) | Two functions, renamed. The domain's 100% coverage gate still applies |
