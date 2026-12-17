# Requirements: Database Foundation

**Feature:** `database-foundation`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-17.
**Source:** `docs/PORT_PLAN.md`, Feature 2 and sections 2 to 4, and `docs/OVERVIEW.md` sections 6, 8 and 9
**Java reference:** the JPA entities in `river-levels-model/` (schema only) and `river-levels-ingestor/src/main/resources/application*.yml` (connection settings)

## Introduction

This feature connects the Python service to PostgreSQL. It adds database settings, a SQLAlchemy engine and session factory, a committed copy of the schema the Java ingestor uses, seed data with the awkward cases the read side must handle, a pytest fixture that builds a clean test database, and a CI job that runs integration tests against a real PostgreSQL.

It adds no queries and no endpoints that return river data. Those come in feature 3 (`station-read-model`), which builds on everything here.

The Java ingestor creates and changes the schema through Hibernate (`ddl-auto: update`) and keeps writing to it. The Python service reads that database and does not own its schema yet. The schema is kept as a single SQL file taken from `pg_dump --schema-only`, so that the later move to Alembic (a baseline migration plus `alembic stamp head`, PORT_PLAN section 4) needs no rework.

### In scope

- A database URL setting, kept secret in logs and reprs
- A synchronous SQLAlchemy 2.0 engine and session factory using psycopg 3, with read-only transactions for the API
- `db/schema.sql` from the live Java database, and `db/seed.sql` with small, hand-written test data
- A Make target to run the integration tests
- A pytest fixture that builds a throwaway test database from those files, with each test isolated
- A CI job with a PostgreSQL service container that runs the integration tests
- `/health/ready`, which reports whether the database is reachable (optional)

### Out of scope (later features or never)

- Alembic and migrations (PORT_PLAN section 4)
- Any change to the schema, including the missing constraints and indexes noted in PORT_PLAN section 3
- Read queries, views and DTOs (feature 3)
- ORM mapping onto domain classes, repositories and the unit of work (the read side uses plain SQL views)
- A Docker image for the app, and running the API inside Compose
- Async database access
- Docker Compose. Local development and tests use the PostgreSQL server already running on the developer's machine

---

## Requirements

### Requirement 1: Database settings

**User story:** As an operator, I want to give the service its database location in one setting, so that the same build runs against my local, test and live databases.

**Acceptance criteria**

1. `Settings` SHALL have a `database_url` field, read from `RIVER_LEVELS_DATABASE_URL` like every other setting.
2. `database_url` SHALL be a `SecretStr`, so that WHEN settings are printed, logged or shown in a repr THEN the password SHALL NOT appear.
3. WHEN no database URL is set THEN the default SHALL point at the `river_levels` database on `localhost:5432` with no credentials in the default, so that a developer only has to supply a user and password (in `.env`) to run the API against their local Java database.
4. IF `RIVER_LEVELS_DATABASE_URL` is set to a value that is not a PostgreSQL URL THEN loading settings SHALL fail with an error that names `database_url` and does not include the value.
5. WHEN the URL uses the plain `postgresql://` scheme THEN the system SHALL use the psycopg 3 driver anyway, so that users can paste a standard URL.
6. `.env.example` and the README configuration table SHALL document the new setting, with no real credentials.

### Requirement 2: Engine and sessions

**User story:** As a developer of the read side, I want one place that creates database connections and sessions, so that queries in later features don't each set up their own.

**Acceptance criteria**

1. The system SHALL provide a function that builds a SQLAlchemy 2.0 `Engine` from `Settings`, using psycopg 3, with `pool_pre_ping` enabled so that dropped connections are replaced.
2. The system SHALL provide a session factory bound to that engine.
3. Sessions from the factory SHALL run their transactions as read-only by default, so that the API cannot change data the Java ingestor owns. IF code in a read-only session tries to write THEN PostgreSQL SHALL reject the statement.
4. WHEN the FastAPI app starts THEN it SHALL create one engine for the process, and WHEN it shuts down THEN it SHALL dispose of the engine.
5. Creating the app SHALL NOT open a database connection, so that the app and `/health` start even when the database is down.
6. The engine and session code SHALL live outside `domain/`, and `lint-imports` SHALL still pass with SQLAlchemy forbidden in the domain.
7. SQLAlchemy and psycopg SHALL be added as runtime dependencies, with `uv.lock` updated.

### Requirement 3: Local PostgreSQL

**User story:** As a developer, I want to use the PostgreSQL server I already run for the Java project, so that I don't need Docker or a second database server.

**Acceptance criteria**

1. This feature SHALL NOT add a `docker-compose.yml`. Docker Compose comes later, with the app image.
2. The README SHALL explain how to point the API at the local Java database (`RIVER_LEVELS_DATABASE_URL`) and the integration tests at the same server (`RIVER_LEVELS_TEST_DATABASE_URL`, Requirement 6).
3. The test database user SHALL need only the right to create and drop its own databases, and the README SHALL say so.
4. CI SHALL use the same PostgreSQL major version as the local server, which is 18.

### Requirement 4: Schema file

**User story:** As a maintainer, I want the Java database's schema committed as SQL, so that tests run against the real table shapes and the later Alembic baseline starts from it.

**Acceptance criteria**

1. `db/schema.sql` SHALL be the output of `pg_dump --schema-only --no-owner --no-privileges` on the live Java database, with a short header comment saying where it came from, the date, and the command used.
2. The file SHALL contain the `station`, `station_reading_type` and `station_reading` tables, their sequences, keys and indexes, exactly as dumped. It MAY contain `processed_file`.
3. The file SHALL NOT be edited by hand apart from the header comment, and SHALL contain no data.
4. WHEN `db/schema.sql` is loaded into an empty database with `psql` THEN it SHALL load without errors.
5. IF the dump differs from the tables listed in PORT_PLAN section 2 THEN PORT_PLAN SHALL be corrected in this feature. Known differences: there is no `max_reading_per_day` view, the database is PostgreSQL 18, and most text columns, `station_reading.time_stamp` and both foreign keys on `station_reading` are nullable.

### Requirement 5: Seed data

**User story:** As a developer of the read side, I want a small, readable data set that includes the awkward cases, so that feature 3's integration tests prove each workaround in PORT_PLAN section 3.

**Acceptance criteria**

1. `db/seed.sql` SHALL be hand-written, short enough to read in one sitting, and SHALL insert only into the tables in `db/schema.sql`.
2. It SHALL include at least:
   - a complete station with a typical range, a location and two measures (for example level and flow)
   - a station with the `-1` typical range sentinel
   - a station with the `0.0` latitude and longitude sentinel
   - two stations sharing one `station_reference`
   - a station with no measures
   - readings for several days, including two readings for one measure on the same UTC day, a reading either side of UTC midnight, and an exact duplicate reading
   - a reading whose `station_id` disagrees with its reading type's station
3. Each awkward case SHALL have a SQL comment saying which PORT_PLAN section 3 caveat it covers.
4. Seed data SHALL use explicit ids and timezone-aware timestamps, so that tests can rely on them.
5. The README or a comment in `seed.sql` SHALL list the cases, so that feature 3 can find them without reading every row.

### Requirement 6: Test database fixture

**User story:** As a developer, I want integration tests to get a clean, seeded database automatically, so that each test is independent and I never touch real data.

**Acceptance criteria**

1. The test suite SHALL provide a session-scoped fixture that creates a new, uniquely named database on the test server, loads `db/schema.sql` and `db/seed.sql` into it, and drops it at the end of the run.
2. The fixture SHALL take the server to use from `RIVER_LEVELS_TEST_DATABASE_URL`, separate from the app's `RIVER_LEVELS_DATABASE_URL`, and SHALL never create, change or drop any database other than the one it created.
3. The suite SHALL provide a function-scoped fixture that gives each test a connection or session inside a transaction that is rolled back afterwards, so that no test sees another test's changes.
4. Integration tests SHALL be marked `integration`. `make test` SHALL run only the tests that need no services, and `make test-integration` SHALL run the integration tests.
5. IF the integration tests are run and the test server cannot be reached THEN they SHALL fail with a message that names the setting and says to check that the server is running. They SHALL NOT be skipped silently.
6. The feature SHALL include integration tests proving that the fixture works: the seeded rows are present, a change in one test is gone in the next, and a write through a read-only session fails.

### Requirement 7: Continuous integration

**User story:** As a maintainer, I want CI to run the integration tests against a real PostgreSQL, so that a change that breaks the database layer can't merge.

**Acceptance criteria**

1. CI SHALL have an integration test job that runs PostgreSQL (same major version as Requirement 3.4) as a service container and runs `make test-integration`.
2. The existing checks job SHALL stay as it is apart from the test command, and SHALL need no services.
3. The integration job SHALL wait for the database to be healthy before running tests.
4. Coverage SHALL stay at or above 90% overall and 100% for the domain. If coverage is combined across the two jobs, the design SHALL say how.
5. Because the workflow file can't be written by the remote tools, the updated `ci.yml` SHALL be supplied for Shane to copy.

### Requirement 8: Readiness endpoint (optional *)

**User story:** As an operator, I want a readiness check that tells me whether the API can reach its database, so that a load balancer or I can tell "up" from "ready".

**Acceptance criteria**

1. WHEN `GET /health/ready` is called and the database answers a trivial query THEN the API SHALL return 200 with a body showing the database as ok.
2. IF the database cannot be reached or does not answer within a short timeout THEN the API SHALL return 503 with a body showing the database as unavailable, and SHALL NOT include connection details or the error text from the driver.
3. `GET /health` SHALL keep working, and keep returning 200, when the database is down.
4. The endpoint SHALL have unit tests with the database check faked, and one integration test against the test database.

### Requirement 9: Quality gates and documentation

**User story:** As a maintainer, I want this feature to meet the same bar as the rest of the code, so that the project stays consistent.

**Acceptance criteria**

1. All new code SHALL pass `mypy --strict`, Ruff and `lint-imports` with the existing configuration and no new blanket ignores.
2. `make check` SHALL still pass without Docker or a database.
3. The README SHALL explain how to run the integration tests and how to point the API at the local Java database.
4. This feature SHALL add an ADR recording that the Java ingestor owns the schema for now, that the Python service reads it with read-only sessions, and how Alembic will take over later.
5. Changes to the `Makefile`, `.github/workflows/ci.yml` and `.pre-commit-config.yaml` SHALL be supplied as files for Shane to copy, because the remote tools can't write them.

---

## Decisions (Shane, 2026-12-17)

1. **Ownership:** the Java ingestor keeps writing this database. The Python service only reads it and doesn't own the schema until the Alembic move.
2. **API paths:** new endpoints under `/api/v1`; the Java paths are not kept (features 4 and 5).
3. **Read-only sessions:** the API's sessions are read-only by default (Requirement 2.3).
4. **No Docker Compose:** use the PostgreSQL server already running locally (Requirement 3).
5. **Database:** the API reads the Java `river_levels` database only (PostgreSQL 18.6, running in Docker on port 5432). No other database is in scope.
6. **Schema dump:** taken on 2026-12-17 and saved as `db/schema.sql`.
