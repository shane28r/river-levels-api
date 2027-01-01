# Port Plan: Java River Levels API to Python

This plan breaks the port of the Java river levels **API** into small features. Each feature ships as its own branch and pull request. Each section below is a self-contained brief that one agent can pick up on its own.

Written 2026-12-17. The Java source is the `river-levels-combined` repository. Treat it as read-only reference.

---

## 1. Scope

**In scope:** the read API only. The Python service reads the PostgreSQL database that the Java ingestor already fills.

**Out of scope, and not to be ported:**

| Java part | Why not |
|---|---|
| `river-levels-ingestor` (CSV ingest, station sync, date range CLI) | The Java ingestor keeps loading the database |
| `river-levels-archiver` (Lambda, S3 upload) | Ingestion concern; AWS is out of scope |
| `ConfigurationProvider`, `SensitiveValueMasker`, AWS config | `pydantic-settings` with `SecretStr` covers config |
| `CreateTestDatabase`, `DatabaseWriter` | Use small SQL seed data and factories instead |
| `GET /version` | Fold the version into `/health` if it is wanted |

**Decisions (Shane, 2026-12-17):**

1. The Java ingestor keeps writing the database. The Python service reads the existing tables through read-only sessions and does **not** own the schema for now. Alembic comes later (see section 4 and ADR 0002).
2. New endpoints live under `/api/v1` and follow `docs/OVERVIEW.md`. The React frontend gets updated to call them, and the old Java paths are not kept.

If either changes, update this file before starting feature 3.

---

## 2. What the Java API does today

Spring Boot, Spring Data JPA, PostgreSQL 18. Source: `river-levels-api/src/main/java/sr/riverlevels/api/` and the entities in `river-levels-model/src/main/java/sr/riverlevels/model/`.

| Java endpoint | Behaviour |
|---|---|
| `GET /station` | All stations: reference, label, lat, lon, and the short form of each reading type (parameter and qualifier). Cached in a controller field forever. |
| `GET /station/{reference}` | One station: reference, label, town, river, EA area, EA region, lat, lon, typical range high and low. |
| `GET /station/{reference}/readingtypes` | The station's reading types: measure, parameter, qualifier, datum type, period, unit, value type. |
| `GET /station/{reference}/dailyreadings?start&end` | `[{timestamp, value}]` daily maximum read from the `max_reading_per_day` view, which was made by hand in the database (see below). ISO instants. With neither given it uses the last 365 days. With one given, the other is that value plus or minus 365 days. Rejects ranges over 5 years. |

All endpoints use `@CrossOrigin`.

### Tables (Hibernate `ddl-auto` built them; confirmed by the dump in `db/schema.sql`)

| Table | Columns |
|---|---|
| `station` | `id` (sequence), `station_reference`, `label`, `town`, `river_name`, `ea_area_name`, `ea_region_name`, `lat`, `lon`, `typical_range_high`, `typical_range_low` |
| `station_reading_type` | `id`, `measure`, `parameter`, `qualifier`, `datum_type`, `period`, `unit_name`, `value_type`, `station_id` |
| `station_reading` | `id`, `station_id` (FK), `station_reading_type_id` (FK), `station_reading` (double), `time_stamp` |
| `processed_file` | `id`, `file_name` (ingestor bookkeeping; the API ignores it) |
| `max_reading_per_day` (view) | Read by the Java daily readings endpoint (`station_id`, `reading_date`, `max_reading`). The view was made by hand in the database: no Java code defines it, and it isn't in `db/schema.sql`. The Python API doesn't use it. |

The dump taken on 2026-12-17 (PostgreSQL 18.6) is in `db/schema.sql`. It shows:

- Every text column is nullable, and so are `station_reading.time_stamp`, `station_reading.station_id` and `station_reading.station_reading_type_id`. The numeric columns (`lat`, `lon`, the typical range, `station_reading`, `period`) and `station_reading_type.station_id` are `NOT NULL`.
- `station_reading` has foreign keys to `station` and `station_reading_type`. `station_reading_type.station_id` has none.
- Each table has its own sequence with increment 50, Hibernate's default.

---

## 3. Schema caveats and how the API works around them

The schema has no blocking problems, but these points shape the read queries:

| Caveat | Workaround in the API |
|---|---|
| No unique constraint on `station.station_reference` or `station_reading_type.measure` | Look up by reference defensively: take the lowest `id`, and log if there is more than one |
| Missing values stored as sentinels: typical range `-1`, lat/lon `0.0` (all columns NOT NULL) | Map those sentinels to `None` in the read model: `-1` on either bound drops the whole typical range, and `0.0` on either coordinate drops the whole location. The domain uses `TypicalRange | None` and `Location | None` |
| `station_reading` holds `station_id` and the reading type, and they could disagree | Count a reading only when `station_reading.station_id` and its reading type's `station_id` agree. `db/daily_maximums.sql` applies this when it fills the table; a reading whose ids disagree is left out |
| The `max_reading_per_day` view the Java API reads was made by hand in the database (no Java code defines it, and it isn't in `db/schema.sql`), and it takes the maximum across every measure at a station, mixing level, flow and different datums | Don't use the view. Work out the daily maximum **per measure**, in the `daily_maximum` table ([ADR 0008](adr/0008-daily-maximums-table.md)) |
| Only index is on `station_reading.station_id` | Too slow for the daily query with the full data, so that reads the `daily_maximum` table instead. A raw readings endpoint would still need an index on `(station_id, time_stamp)` |
| Duplicate readings are possible (no unique key on type plus timestamp) | The daily maximum is unaffected. Any raw readings endpoint must tolerate duplicates |
| `station_reading.time_stamp` and both of its foreign keys are nullable | Skip readings with no timestamp or no reading type |

## 4. Moving to Alembic later

1. Turn the `pg_dump --schema-only` output into a baseline migration.
2. Run `alembic stamp head` on the live database, so the baseline is recorded without running.
3. Set the Java ingestor's `spring.jpa.hibernate.ddl-auto` to `validate`, so only Alembic changes the schema.
4. Then the first real migrations: unique constraints, the missing foreign key on `station_reading_type.station_id`, the `station_reading (station_id, time_stamp)` index if an endpoint needs it, and the `daily_maximum` table, which is created by `db/daily_maximums.sql` until then.

Feature 2 keeps that dumped schema as a single SQL file, so this later move needs no rework.

---

## 5. How every feature is run

Every feature follows Shane's 3-stage process (skill `/3-stage-process`):

1. **Requirements** in `docs/features/<feature-name>/requirements.md`: user stories and EARS acceptance criteria.
2. **Design** in `docs/features/<feature-name>/design.md`: architecture, data models, interfaces, errors, testing strategy, Mermaid where it helps.
3. **Tasks** in `docs/features/<feature-name>/tasks.md`: numbered tasks, dependencies, requirement mapping, optional tasks marked `*`.

Stop for Shane's explicit approval after each stage. Don't commit or push until Shane says so. Each feature gets its own branch and PR into `main`. Follow the layering in `docs/OVERVIEW.md`, which `import-linter` enforces: the domain imports nothing outward, and the API reads through views and DTOs.

---

## 6. Features, in order

```mermaid
graph LR
  F1[1 domain-model] --> F3[3 station-read-model]
  F2[2 database-foundation] --> F3
  F3 --> F4[4 stations-api]
  F3 --> F5[5 daily-readings-api]
```

Features 1 and 2 can run in parallel. Feature 5 builds on feature 4's shared HTTP pieces (now done).

### Feature 1: `domain-model`

- **Size:** S
- **Depends on:** project skeleton (done)
- **Layer:** `domain/`
- **Scope:** pure, framework-free domain types for the read side:
  - `Station` (reference, label, town, river name, EA area, EA region, optional `Location`, optional `TypicalRange`, measures)
  - `Measure` (id, parameter, qualifier, datum type, period, unit, value type)
  - `TypicalRange` value object, with the invariant `low < high` and `classify(value) -> LevelStatus`
  - `Location` value object (lat and lon, range-checked)
  - `LevelStatus` enum: `LOW`, `NORMAL`, `HIGH`, `UNKNOWN`
  - `DailyReading` value object (date, measure id, max value)
  - domain exceptions such as `StationNotFoundError`
- **Not in scope:** commands, events, message bus, ingestion rules. Those are ingestion concerns.
- **Java sources:** `river-levels-model/.../Station.java`, `StationReadingType.java`, `StationReading.java`, and their tests in `river-levels-model/src/test/`.
- **Redesign:** replace the `-1` and `0.0` sentinels with `None`. Use `Decimal` or `float` deliberately and record the choice in the design.
- **Tests:** unit tests, plus Hypothesis properties (for example, `classify` is monotonic in the value).

### Feature 2: `database-foundation`

- **Size:** S
- **Depends on:** project skeleton
- **Layer:** `config.py`, infrastructure, CI
- **Scope:**
  - Database settings (`RIVER_LEVELS_DATABASE_URL` as `SecretStr`) in `config.py`
  - SQLAlchemy 2.0 engine and session factory (sync, psycopg 3), with read-only transactions for the API
  - Local runs and tests use the PostgreSQL 18 server already running for the Java project; no Docker Compose
  - `db/schema.sql`, taken from `pg_dump --schema-only` of the live Java database, and `db/seed.sql` with a few stations, measures and readings, covering each caveat in section 3
  - A pytest fixture that builds a clean database from those files
  - A PostgreSQL 18 service container in GitHub Actions, and an integration test job
  - `/health/ready` checking the database is reachable (optional, marked `*`)
- **Not in scope:** Alembic (see section 4), Docker Compose, Docker image for the app.
- **Java sources:** schema only (section 2). Also `river-levels-ingestor/src/main/resources/application*.yml` for connection settings.
- **Note:** the remote tools can't write `.github/workflows/`. Attach workflow changes for Shane to copy.

### Feature 3: `station-read-model`

- **Size:** M
- **Depends on:** 1, 2
- **Layer:** `views/` (read side: DTOs, port, row mapping and the SQL implementation)
- **Scope:** read-only queries returning DTOs or domain value objects:
  - `list_stations()`: every station with its measures' parameter and qualifier, in one query. **Left join**, so stations with no measures still appear.
  - `get_station(reference)`: full detail and measures, or raises `StationNotFoundError`
  - `daily_max_readings(reference, measure_id | None, start, end)`: daily maximum **per measure**, read from the `daily_maximum` table since 2027-01-01 (at first computed from `station_reading` in the query), not from the `max_reading_per_day` view
  - Sentinel mapping and defensive reference lookup (section 3)
- **Java sources:** `api/station/StationService.java`, `StationRepository.java`, `api/station_reading/StationReadingService.java`, `StationDailyReadingRepository.java`, `api/common/ReadOnlyRepository.java`. Tests: `StationServiceTest.java`, `StationReadingServiceTest.java`.
- **Redesign:** Java runs one extra query per station in the list and uses an inner join that hides stations without measures. Don't copy either.
- **Tests:** integration tests against the seeded PostgreSQL, covering each caveat in section 3.

### Feature 4: `stations-api`

- **Status:** done. Requirements, design and tasks in `docs/features/stations-api/`.
- **Size:** M
- **Depends on:** 3
- **Layer:** `entrypoints/api/`
- **Scope:**
  - `GET /api/v1/stations`: list (reference, label, location, measures summary)
  - `GET /api/v1/stations/{reference}`: detail including typical range and full measures (replaces Java's `/readingtypes`)
  - Pydantic v2 response schemas, separate from domain types
  - RFC 9457 Problem Details: 404 for an unknown station (Java returns 500)
  - CORS for the React frontend's origin, from settings
  - `ETag` and `Cache-Control` on both endpoints, replacing Java's never-refreshed in-memory cache (optional, marked `*`)
- **Not in scope:** filters, pagination, rivers. Those are later OVERVIEW work.
- **Java sources:** `api/station/StationController.java`, `StationRecord.java`, `StationListRecord.java`, `StationReadingTypeRecord.java`, `StationReadingTypeShortRecord.java`. Tests: `StationControllerTest.java`, `StationListRecordTest.java`, `StationRecordTest.java`.
- **Tests:** API tests with `tests.fakes.FakeStationReadModel` (fast), and one end-to-end test against the seeded database.
- **Wiring:** build `SqlStationReadModel` from the read-only session factory in the app lifespan, and give routes the `StationReadModel` port.

### Feature 5: `daily-readings-api`

- **Status:** done. Requirements, design and tasks in `docs/features/daily-readings-api/`. Dates are `YYYY-MM-DD` UTC days rather than instants, and the default range is 365 days counting both ends (see [ADR 0005](adr/0005-daily-readings-dates.md)).
- **Size:** S to M
- **Depends on:** 3 and 4. Feature 4 built the shared pieces: the Problem Details handlers and table in `entrypoints/api/problems.py` (422 with an `errors` member already works for any validation error), `ReadModelUnavailableError` (503, raised by `daily_max_readings` too), the `/api/v1` prefix, the read model dependency, CORS and `cached_json_response` for `ETag`s. Add `MeasureNotFoundError` to `DOMAIN_PROBLEMS` with its own `type` (for example `/problems/measure-not-found`) and route a `ValueError` from bad dates to a 422 before calling the read model. A 422's `errors` keep Pydantic's `msg`, which for a custom validator is `"Value error, <your message>"`, so validator messages must not include the rejected value, or the input is echoed back after all. Declare the route with `methods=["GET", "HEAD"]` and `responses=CACHED_RESPONSES` like the station routes.
- **Layer:** `entrypoints/api/`
- **Scope:**
  - `GET /api/v1/stations/{reference}/readings/daily?start&end&measure`
  - Defaults kept from Java: neither date gives the last 365 days. One date gives the other as plus or minus 365 days.
  - 422 Problem Details for unparseable or timezone-naive dates, and for `start` after `end`. Java silently ignores bad dates.
  - A maximum range, configurable, with an error message that matches the real limit. Java allows 5 years but says 365 days.
  - 404 for an unknown station
  - The response groups values by measure, so level and flow never mix
- **Java sources:** `api/station_reading/StationReadingController.java`, `StationReadingService.java`, `StationDailyReading.java`, `StationDailyReadingRecord.java`, `StationDailyReadingCompositeKey.java`. Tests: `StationReadingControllerTest.java`, `StationReadingServiceTest.java`, `StationDailyReadingRecordTest.java`, `StationReadingTestUtils.java`.
- **Tests:** unit tests for the date defaulting and validation (a good fit for parametrised tests), and API tests with `tests.fakes.FakeStationReadModel` and an end-to-end test as in feature 4.
- **Wiring:** use the `SqlStationReadModel` that feature 4 builds in the app lifespan, through `StationReadModelDep`. Its `daily_max_readings` takes inclusive UTC dates and raises `ValueError` if `start` is after `end` or either is a `datetime`, so validate first.

---

## 7. After these five

Pick up from `docs/OVERVIEW.md` as wanted: latest reading and level status per station, raw readings with cursor pagination, rivers, then Alembic adoption (section 4). Ingestion stays in Java unless Shane decides to port it.
