# Implementation Plan: Database Foundation

**Feature:** `database-foundation`
**Stage:** 3 of 3 (Implementation Planning). Approved and implemented 2026-12-17.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-17

Tasks marked with `*` are optional. Each task says which requirements it covers (`R2.3` means Requirement 2, criterion 3) and which tasks must come first. Work happens on `feature/database-foundation`, branched from `main`. Nothing is committed or pushed until Shane says so; Shane prefers one squashed commit per feature.

Checks run in the cloud container and the files are copied to the repo, as for earlier features. For the integration tests the container needs its own PostgreSQL 18 (installed from the Ubuntu or PGDG packages), and Shane runs `make test-integration` once on the Mac against the Docker database. Files the remote tools can't write (`Makefile`, `.github/workflows/ci.yml`) are attached for Shane to copy.

---

## Tasks

- [x] **1. Add the database dependencies**
  - `uv add sqlalchemy "psycopg[binary]"` (SQLAlchemy 2.0 series, psycopg 3), and update `uv.lock`.
  - The binary extra bundles libpq, so nobody needs PostgreSQL client libraries installed.
  - Confirm `uv sync --locked`, `make check` and `filterwarnings = ["error"]` still pass.
  - _Requirements: R2.7_
  - _Depends on: none_

- [x] **2. Add the database settings**
  - In `config.py`: `database_url: SecretStr` with the no-credentials default, `database_connect_timeout_seconds: int` (default 5, must be positive), `hide_input_in_errors=True`, and the `_use_psycopg_driver` validator from design §3.
  - Add both URLs to `.env.example` with a `<password>` placeholder.
  - _Requirements: R1.1 to R1.6_
  - _Depends on: 1_

- [x] **3. Add the engine, session factory and database check**
  - New `src/river_levels/adapters/database.py` with `create_engine_from_settings`, `make_session_factory(engine, *, read_only=True)` and `check_database`, as in design §4.
  - Confirm `make arch` passes (SQLAlchemy stays out of the domain).
  - _Requirements: R2.1, R2.2, R2.3, R2.6_
  - _Depends on: 2_

- [x] **4. Create the engine in the app lifespan**
  - `create_app` gains a lifespan that puts `engine` and `session_factory` on `app.state` and disposes of the engine on shutdown (design §5).
  - The existing `/health` tests must still pass with no database running.
  - _Requirements: R2.4, R2.5_
  - _Depends on: 3_

- [x] **5. Unit tests for settings and the database adapter**
  - `tests/unit/test_config.py`: default URL; `postgresql://` and `postgres://` rewritten; a non-PostgreSQL URL fails naming `database_url` and without the value; the password isn't in `repr(settings)` or `str(settings)`. Add the new variable to the `clean_environment` fixture.
  - `tests/unit/adapters/test_database.py`: psycopg driver and `pool_pre_ping`; read-only option on the default factory and not with `read_only=False`; `check_database` returns `False` against a closed local port within the timeout.
  - Total coverage stays at or above 90% with no database.
  - _Requirements: R1.2 to R1.5, R2.1 to R2.3, R9.1, R9.2_
  - _Depends on: 2, 3_

- [x] **6. Add the header to `db/schema.sql`**
  - Prepend the header comment (source, 2026-12-17, PostgreSQL 18.6, the `docker exec ... pg_dump` command, "don't edit by hand; re-dump instead"). Change nothing else.
  - _Requirements: R4.1, R4.2, R4.3_
  - _Depends on: none_

- [x] **7. Write `db/seed.sql`**
  - The stations, measures and readings in design §7.2, with explicit ids, `+00` timestamps, a case list at the top and a comment on each awkward row naming its PORT_PLAN §3 caveat.
  - _Requirements: R5.1 to R5.5_
  - _Depends on: 6_

- [x] **8. Add the SQL loader and integration fixtures**
  - `tests/integration/sql_files.py` with `load_sql_file` (skips lines starting with `\`).
  - `tests/integration/conftest.py` with `TestDatabaseSettings`, the fixtures in design §8 and the hook that marks every test in the folder `integration`.
  - An unreachable or unset test server makes the run fail with the setting name and a hint, not skip.
  - Remove `tests/integration/.gitkeep`.
  - _Requirements: R6.1 to R6.5_
  - _Depends on: 3, 6, 7_

- [x] **9. Integration tests for the fixtures**
  - `tests/integration/test_database_fixture.py`: schema and seed load (row counts per table); a row inserted in one test is gone in the next; a write through the read-only factory raises; `SELECT 1` works through the production engine.
  - _Requirements: R2.3, R4.4, R5.2, R6.3, R6.6_
  - _Depends on: 8_

- [x] **10. Split the test targets in the Makefile** (supplied for Shane to copy)
  - `test` runs `pytest -m "not integration"` with coverage; new `test-integration` runs `pytest -m integration`. `check` is unchanged.
  - _Requirements: R6.4, R9.2, R9.5_
  - _Depends on: 8_

- [x] **11. Add the CI integration job** (supplied for Shane to copy)
  - New `integration` job with a `postgres:18` service container and health check, `RIVER_LEVELS_TEST_DATABASE_URL` set, running `make test-integration` (design §10). The `checks` job is unchanged.
  - _Requirements: R3.4, R7.1 to R7.5_
  - _Depends on: 10_

- [x] **12. Write ADR 0002**
  - `docs/adr/0002-read-the-java-schema.md`: the Java ingestor owns the schema, the API reads with read-only sessions, the schema is a dumped file, and Alembic takes over later. Add it to the ADR index.
  - _Requirements: R9.4_
  - _Depends on: none_

- [x] **13. Correct `docs/PORT_PLAN.md`**
  - Section 1 assumptions marked decided; section 2 adds PostgreSQL 18 and the nullable columns and marks the view as absent; section 3's view caveat updated; feature 2's brief drops Docker Compose and PostgreSQL 16 (design §9).
  - _Requirements: R4.5_
  - _Depends on: none_

- [x] **14. Update the README**
  - Configuration rows for `RIVER_LEVELS_DATABASE_URL`, `RIVER_LEVELS_DATABASE_CONNECT_TIMEOUT_SECONDS` and `RIVER_LEVELS_TEST_DATABASE_URL`; how to point the API at the local Java database; an "Integration tests" section (the `CREATEDB` right, `make test-integration`, clean-up command for leftover `river_levels_test_*` databases); `make test-integration` in the commands table; Phase 1b roadmap wording if it needs it.
  - _Requirements: R1.6, R3.1 to R3.3, R9.3_
  - _Depends on: 2, 8, 10_

- [x] **15. Add `/health/ready`\***
  - `ReadinessResponse` in `schemas.py`; `get_database_check` dependency and the route in `routes/health.py` (design §6). 200 when the check passes, 503 when it fails, no driver text in the body.
  - _Requirements: R8.1, R8.2, R8.3_
  - _Depends on: 4_

- [x] **16. Tests for `/health/ready`\***
  - Unit: 200 and 503 bodies with the check overridden; `/health` still 200 when the check fails.
  - Integration: `/health/ready` is 200 against the test database.
  - _Requirements: R8.4_
  - _Depends on: 8, 15_

- [x] **17. Final verification**
  - `make check` passes in the container with no database; `make test-integration` passes in the container against PostgreSQL 18.
  - Shane runs `make test-integration` once on the Mac against the Docker database, and `make run` with `.env` pointing at `river_levels` (plus `/health/ready` if task 15 was done).
  - Copy all files to the repo, attach the Makefile and `ci.yml`, and stop for Shane to review and commit.
  - _Requirements: R9.1, R9.2_
  - _Depends on: all others chosen_

---

## Order of work

```mermaid
graph LR
  T1[1 deps] --> T2[2 settings] --> T3[3 database.py] --> T4[4 lifespan]
  T2 --> T5[5 unit tests]
  T3 --> T5
  T6[6 schema header] --> T7[7 seed]
  T3 --> T8[8 fixtures]
  T7 --> T8 --> T9[9 fixture tests]
  T8 --> T10[10 Makefile] --> T11[11 CI]
  T4 --> T15[15 ready*] --> T16[16 ready tests*]
  T8 --> T16
  T12[12 ADR] 
  T13[13 PORT_PLAN]
  T10 --> T14[14 README]
```

Tasks 6, 7, 12 and 13 need no code and can be done at any point.

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 Database settings | 2, 5, 14 |
| R2 Engine and sessions | 1, 3, 4, 5, 9 |
| R3 Local PostgreSQL | 11, 14 |
| R4 Schema file | 6, 9, 13 |
| R5 Seed data | 7, 9 |
| R6 Test database fixture | 8, 9, 10 |
| R7 Continuous integration | 11 |
| R8 Readiness endpoint* | 15*, 16* |
| R9 Quality gates and documentation | 5, 10, 12, 14, 17 |
