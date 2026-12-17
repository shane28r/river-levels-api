# Design: Database Foundation

**Feature:** `database-foundation`
**Stage:** 2 of 3 (Design). Approved 2026-12-17; updated after the code review.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-17

## 1. Overview

This feature adds the plumbing between the Python service and the Java ingestor's PostgreSQL database, and nothing that reads river data yet:

- a `database_url` setting, kept secret
- `adapters/database.py`, which builds the SQLAlchemy engine and a session factory whose transactions are read-only
- an app lifespan that creates the engine once per process, gives routes only the read-only session factory and a database check, and disposes of the engine on shutdown
- `db/schema.sql` (the dumped Java schema, already in the repo) and `db/seed.sql` (hand-written test data)
- integration test fixtures that build a throwaway database on the developer's existing server, and give each test a transaction that is rolled back
- a CI job that runs those tests against a PostgreSQL 18 service container
- `GET /health/ready` (optional)
- ADR 0002 on schema ownership, and corrections to `PORT_PLAN.md`

### Design principles

1. **Read, don't own.** Java creates and changes the schema. Python reads it through read-only transactions, so a bug in this service can't damage data it doesn't own (ADR 0002).
2. **The dump is the source of truth.** `db/schema.sql` stays exactly as `pg_dump` wrote it, plus a header comment. Re-dumping replaces the file; nothing in this repo hand-maintains table definitions.
3. **Tests never touch real data.** Integration tests run in a database they create and drop themselves, and only that database.
4. **No services for `make check`.** Everything that needs PostgreSQL is marked `integration` and runs in its own target and CI job.
5. **Starting the app never needs the database.** Creating the engine opens no connection, so `/health` works when PostgreSQL is down.

---

## 2. Components

```mermaid
graph TD
  subgraph entrypoints
    APP[api/app.py<br/>create_app + lifespan]
    READY[api/routes/health.py<br/>/health, /health/ready]
  end
  subgraph adapters
    DB[adapters/database.py<br/>create_engine_from_settings<br/>read_only_engine<br/>make_session_factory<br/>check_database<br/>make_database_check]
  end
  CFG[config.py<br/>Settings.database_url]
  PG[(PostgreSQL 18<br/>Java river_levels)]

  APP --> CFG
  APP --> DB
  READY --> DB
  DB --> CFG
  DB --> PG
```

Feature 3 adds `views.py`, which takes a `Session` from the factory on `app.state` and runs SQL against the Java tables.

### File changes

```
src/river_levels/
├── config.py                        # + database_url, database_connect_timeout_seconds
├── adapters/database.py             # new
└── entrypoints/api/
    ├── app.py                       # + lifespan: session factory and database check on app.state
    ├── routes/health.py             # + /health/ready (optional)
    └── schemas.py                   # + ReadinessResponse (optional)
db/
├── schema.sql                       # dumped 2026-12-17; + header comment
└── seed.sql                         # new
tests/
├── unit/test_config.py              # + database_url tests
├── unit/adapters/test_database.py   # new: engine and session factory options, check_database failure
├── unit/entrypoints/test_ready.py   # new (optional): readiness with a fake check
└── integration/
    ├── conftest.py                  # new: test database fixtures, integration marker
    ├── sql_files.py                 # new: load_sql_file()
    ├── test_database_fixture.py     # new: seed present, isolation, read-only
    ├── test_sql_files.py            # new: the loader keeps SQL and refuses unknown meta-commands
    └── test_ready.py                # new (optional): readiness against the test database
tests/helpers.py                     # new: SENSITIVE and closed_local_port, shared by tests
tests/conftest.py                    # settings fixture ignores .env and points at a closed port
docs/adr/0002-read-the-java-schema.md  # new
docs/adr/README.md                     # index row
docs/PORT_PLAN.md                      # corrections (section 9)
README.md, .env.example                # configuration and how to run integration tests
pyproject.toml, uv.lock                # sqlalchemy, psycopg[binary]
Makefile, .github/workflows/ci.yml     # supplied for Shane to copy
```

---

## 3. Settings (`config.py`)

```python
DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/river_levels"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RIVER_LEVELS_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,      # a bad URL's value (and password) never appears in errors
    )
    ...
    database_url: SecretStr = SecretStr(DEFAULT_DATABASE_URL)
    database_connect_timeout_seconds: int = Field(default=5, gt=0)

    @field_validator("database_url", mode="after")
    @classmethod
    def _use_psycopg_driver(cls, value: SecretStr) -> SecretStr: ...
```

`_use_psycopg_driver`:

| Input scheme | Result |
|---|---|
| `postgresql+psycopg://` | unchanged |
| `postgresql://` or `postgres://` | rewritten to `postgresql+psycopg://` (Req 1.5) |
| anything else, or unparseable | `ValueError("database_url must be a PostgreSQL URL")` (Req 1.4) |

Parsing uses `sqlalchemy.engine.make_url`, so the rules match what the engine accepts. The error text never includes the value, and `hide_input_in_errors` stops Pydantic adding it.

The default has no user or password (Req 1.3). Locally, `.env` supplies the full URL, for example `RIVER_LEVELS_DATABASE_URL=postgresql://postgres:<password>@localhost:5432/river_levels`.

`database_connect_timeout_seconds` caps how long a connection attempt waits. It keeps `/health/ready` quick when the server is unreachable.

---

## 4. Engine and sessions (`adapters/database.py`)

```python
def create_engine_from_settings(settings: Settings) -> Engine:
    """Build the process-wide engine. Opens no connection."""
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )

def read_only_engine(engine: Engine) -> Engine:
    """A view of the engine whose transactions are read-only. Shares the pool."""
    return engine.execution_options(postgresql_readonly=True)

def make_session_factory(engine: Engine, *, read_only: bool = True) -> sessionmaker[Session]:
    """Sessions whose transactions are read-only unless read_only=False."""
    bind = read_only_engine(engine) if read_only else engine
    return sessionmaker(bind=bind, expire_on_commit=False)

DatabaseCheck = Callable[[], bool]

def check_database(engine: Engine) -> bool:
    """True when the database answers SELECT 1, False on any database error."""

def make_database_check(engine: Engine) -> DatabaseCheck:
    """check_database bound to the engine, so callers need no SQLAlchemy types."""
```

**Read-only transactions (Req 2.3).** SQLAlchemy's PostgreSQL dialect supports the `postgresql_readonly` execution option for psycopg 3. It sets the connection's `read_only` attribute, so every transaction begins as `READ ONLY`, and PostgreSQL rejects writes with `ReadOnlySqlTransaction`. SQLAlchemy resets the attribute when the connection goes back to the pool, so the shared pool is not affected; an integration test proves it. `read_only=False` exists for tests that set up data and for later write features. The API never uses it.

`expire_on_commit=False` because the read side returns plain values after the session closes.

**`check_database`** runs `SELECT 1` on a fresh connection inside `SET LOCAL statement_timeout` set to `CHECK_STATEMENT_TIMEOUT` (`2s`), so the worst case is the connect timeout plus 2 seconds. It catches `sqlalchemy.exc.SQLAlchemyError` (which wraps psycopg errors), logs one single-line warning with the exception class and the driver's message (not SQLAlchemy's SQL echo or help link), and returns `False`. psycopg messages name the host and port but never the password, and they go only to the server log.

**Layering.** `database.py` sits in `adapters`, and imports SQLAlchemy and `river_levels.config`. The domain stays free of both, which the existing import-linter contracts already check (Req 2.6). Entrypoints use the adapter's functions and `DatabaseCheck` type but never import SQLAlchemy or psycopg themselves; a third import-linter contract ("Entrypoints reach the database only through adapters") enforces this, so later routes go through views and the service layer.

---

## 5. App lifespan (`entrypoints/api/app.py`)

```python
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine_from_settings(settings)
        try:
            app.state.session_factory = make_session_factory(engine)
            app.state.database_check = make_database_check(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="River Levels API", version=__version__, lifespan=lifespan)
    ...
```

`create_engine` opens no connection, so startup works with the database down (Req 2.4, 2.5). The writable engine never goes on `app.state`: routes get only the read-only session factory and the readiness check, so no route can reach a read-write connection by mistake. The shared `client` fixture runs the lifespan through `TestClient` with settings that ignore `.env` and point at a closed local port, so unit tests prove this with no server and can never reach a real database.

---

## 6. Readiness endpoint (optional *)

```python
class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, Literal["ok", "unavailable"]]

def get_database_check(request: Request) -> DatabaseCheck:
    check: DatabaseCheck = request.app.state.database_check   # built in the lifespan
    return check

@router.get("/health/ready", responses={503: {"model": ReadinessResponse}})
def ready(response: Response, check: Annotated[DatabaseCheck, Depends(get_database_check)]) -> ReadinessResponse:
    ok = check()
    response.status_code = 200 if ok else 503
    return ReadinessResponse(status="ready" if ok else "not_ready",
                             checks={"database": "ok" if ok else "unavailable"})
```

Unit tests swap the check with `app.dependency_overrides[get_database_check]`, so no database is needed. The body never carries driver error text (Req 8.2). `/health` is unchanged and never touches the database (Req 8.3).

---

## 7. Schema and seed files

### 7.1 `db/schema.sql`

Dumped on 2026-12-17 from the Java database (PostgreSQL 18.6 in Docker) with:

```
docker exec <container> pg_dump --schema-only --no-owner --no-privileges -U postgres -d river_levels
```

The only change is a header comment above the dump stating the source, date, server version and command, and saying not to edit by hand (Req 4.1, 4.3). It holds `processed_file`, `station`, `station_reading`, `station_reading_type`, their sequences (increment 50, Hibernate's default), primary keys, the `station_id` index, and the two foreign keys on `station_reading`. There is no `max_reading_per_day` view.

The `\restrict` and `\unrestrict` lines are psql meta-commands that pg_dump 18 adds as a guard against a malicious server injecting commands into a restore. They stay in the file. The loader skips them (7.3).

To refresh: re-run the command, keep the header, and review the diff. The `\restrict` key changes on every dump.

### 7.2 `db/seed.sql`

Hand-written, about 80 lines, one `INSERT` per table, explicit ids, timestamps with `+00`. A comment block at the top lists the cases (Req 5.5). At the end, `setval` moves each sequence past the seeded ids (station 100, reading type 1000, reading 2000), so a later test that inserts with `nextval()` doesn't collide. Measure notations follow the EA pattern but the stations are invented.

| Station id | Reference | Case | PORT_PLAN §3 caveat |
|---|---|---|---|
| 1 | `T1001` | Complete: range 0.20 to 1.50, lat 51.50, lon -0.12. Measures 101 (level, Stage, mASD) and 102 (flow, m3/s) | Baseline; level and flow mustn't mix |
| 2 | `T1002` | Typical range `-1` / `-1` | Range sentinel |
| 3 | `T1003` | Latitude and longitude `0.0` | Location sentinel |
| 4 | `T1004` | First of a duplicate reference (lower id wins) | No unique reference |
| 5 | `T1004` | Second of the duplicate | No unique reference |
| 6 | `T1006` | No measures | Left join |

| Reading | Measure | Time (UTC) | Value | Case |
|---|---|---|---|---|
| 1001 | 101 | 2026-12-01 06:00 | 0.50 | Two readings on one day |
| 1002 | 101 | 2026-12-01 18:00 | 0.80 | Two readings on one day |
| 1003 | 101 | 2026-12-01 23:45 | 0.90 | Just before midnight: day max 0.90 |
| 1004 | 101 | 2026-12-02 00:15 | 0.40 | Just after midnight: belongs to 2 Dec |
| 1005 | 101 | 2026-12-02 00:15 | 0.40 | Exact duplicate of 1004 |
| 1006 | 102 | 2026-12-01 12:00 | 12.50 | Flow on the same day; must not become the level max |
| 1007 | 101 | 2026-12-03 09:00 | 0.60 | `station_id` = 2, but measure 101 belongs to station 1 |
| 1008 | 201 | 2026-12-01 12:00 | 1.10 | Reading on the sentinel-range station |
| 1009 | 101 | none | 5.00 | No timestamp: must be skipped (nullable columns) |
| 1010 | none (station 1) | 2026-12-01 12:00 | 6.00 | No reading type: must be skipped (nullable columns) |

So feature 3's expected daily maxima for measure 101 are 0.90 on 1 Dec, 0.40 on 2 Dec and 0.60 on 3 Dec (reading 1007 counts for station 1 via its measure; 1009 and 1010 are larger than any level value, so a query that doesn't skip them gets the wrong answer). Measures 201, 301, 401 and 501 give stations 2 to 5 one level measure each.

### 7.3 Loading SQL files (`tests/integration/sql_files.py`)

```python
def load_sql_file(connection: psycopg.Connection[Any], path: Path) -> None:
    """Run a SQL file, skipping pg_dump's \\restrict and \\unrestrict lines."""
```

It reads the file, drops the `\restrict` and `\unrestrict` lines, raises `ValueError` naming the line for any other psql meta-command (so a dump that needs `psql` fails loudly instead of loading half its contents), and executes the rest in one `execute` call, passed as bytes because psycopg types `str` queries as `LiteralString`. psycopg 3 runs several statements in one call when there are no parameters. This avoids needing `psql` on the developer's Mac, where PostgreSQL runs only in Docker. The dump sets `search_path` to empty for its own session; the loader's connection is closed afterwards, so this doesn't leak.

---

## 8. Integration test fixtures (`tests/integration/conftest.py`)

```mermaid
sequenceDiagram
  participant P as pytest session
  participant S as Test server (RIVER_LEVELS_TEST_DATABASE_URL)
  participant T as river_levels_test_<hex>
  P->>S: connect (fail with a clear message if unreachable)
  P->>S: CREATE DATABASE river_levels_test_<hex>
  P->>T: load db/schema.sql, then db/seed.sql
  loop each test
    P->>T: BEGIN (connection fixture)
    Note over P,T: test runs; session joins with savepoints
    P->>T: ROLLBACK
  end
  P->>S: DROP DATABASE river_levels_test_<hex> WITH (FORCE)
```

| Fixture | Scope | What it gives |
|---|---|---|
| `test_server_url` | session | URL from `TestDatabaseSettings` (prefix `RIVER_LEVELS_TEST_`, reads `.env`). Connects once; on failure calls `pytest.fail` naming `RIVER_LEVELS_TEST_DATABASE_URL` and saying to check the server is running (Req 6.5) |
| `test_database_url` | session | Creates `river_levels_test_<8 hex>` (a user without `CREATEDB` gets a `pytest.fail` saying so), loads schema and seed, yields its URL, then drops **that name only** (Req 6.1, 6.2) |
| `engine` | session | `create_engine_from_settings(Settings(database_url=...))`, so the production code path is used. Disposed at the end |
| `connection` | function | A connection with an open transaction, rolled back after the test (Req 6.3) |
| `session` | function | `Session(bind=connection, join_transaction_mode="create_savepoint")`: a test can commit and still be rolled back |
| `read_only_session_factory` | session | `make_session_factory(engine)`, the factory the API uses |

The test server URL points at a maintenance database such as `postgres`, because `CREATE DATABASE` can't run inside the database being created. The user needs `CREATEDB` (Req 3.3); the default `postgres` user has it.

**Marker.** `pytest_collection_modifyitems` in `tests/integration/conftest.py` adds the `integration` marker to every test collected under that folder, so no test can forget it. `make test` runs `pytest -m "not integration"`; `make test-integration` runs `pytest -m integration` (Req 6.4).

**If a run is killed** before teardown, a `river_levels_test_*` database can be left behind. The fixture never drops databases it didn't create, so the README gives a one-line manual clean-up command instead.

---

## 9. Documentation changes

- **ADR 0002, "Read the Java ingestor's schema":** context (Hibernate `ddl-auto: update` owns the tables; shared database), decision (read-only sessions, dumped schema file, no migrations yet), consequences (no schema fixes until Alembic; the path in PORT_PLAN section 4).
- **PORT_PLAN:** section 1 assumptions marked decided; section 2 gains the PostgreSQL 18 version and the nullable columns, and the view is marked as not present in the current database; section 3's view caveat becomes "the view doesn't exist; compute per measure"; feature 2's brief drops Docker Compose and PostgreSQL 16.
- **README:** configuration table rows for both URLs, an "Integration tests" section (set `RIVER_LEVELS_TEST_DATABASE_URL`, run `make test-integration`, clean-up command), and the new Make target in the commands table.
- **`.env.example`:** both URLs with a `<password>` placeholder.

---

## 10. CI and Makefile (supplied for Shane to copy)

**Makefile:**

```make
test:
	uv run pytest -m "not integration" --cov --cov-report=term-missing

test-integration:
	uv run pytest -m integration
```

`check` is unchanged, so it still needs no database (Req 9.2).

**`.github/workflows/ci.yml`:** the `checks` job is unchanged (its `make test` now skips integration tests). A new job:

```yaml
  integration:
    name: Integration tests (PostgreSQL 18)
    runs-on: ubuntu-latest
    timeout-minutes: 10
    services:
      postgres:
        image: postgres:18
        env:
          POSTGRES_PASSWORD: postgres
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready --health-interval 5s
          --health-timeout 5s --health-retries 10
    env:
      RIVER_LEVELS_TEST_DATABASE_URL: postgresql://postgres:postgres@localhost:5432/postgres
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.4.2
        with: { enable-cache: true, python-version: "3.12" }
      - run: uv sync --locked
      - run: make test-integration
```

GitHub waits for the service's health check before running steps (Req 7.3). `timeout-minutes` stops a hung database step from running for hours.

**Coverage (Req 7.4).** The gate stays in the `checks` job only: 90% overall and 100% for the domain, from unit tests. `adapters/database.py` is mostly unit-testable because building an engine opens no connection, and `check_database`'s failure path can be tested against a closed local port. Its success path is covered only by the integration job, which is fine for the 90% gate. The integration job runs without coverage. Combining coverage across jobs isn't worth the workflow complexity yet.

---

## 11. Error handling

| Situation | Behaviour |
|---|---|
| `RIVER_LEVELS_DATABASE_URL` not PostgreSQL or unparseable | Settings fail to load: `ValidationError` naming `database_url`, value hidden |
| Database down at startup | App starts; `/health` 200; `/health/ready` 503 |
| Database down during a request (feature 3) | SQLAlchemy raises `OperationalError`; feature 4 maps it to a 503 Problem Details |
| Write attempted through an API session | PostgreSQL raises `ReadOnlySqlTransaction`, surfaced as `sqlalchemy.exc.InternalError` |
| Stale pooled connection | `pool_pre_ping` replaces it transparently |
| Test server unreachable | `pytest.fail` with the setting name and a hint, not a skip |
| `RIVER_LEVELS_TEST_DATABASE_URL` unset | Same `pytest.fail`, saying the setting is missing |
| Test user lacks `CREATEDB` | `pytest.fail` saying to grant it |
| A SQL file has a psql meta-command other than `\restrict` | `ValueError` naming the line |

---

## 12. Testing strategy

| Test | Layer | Needs a database | Covers | Requirements |
|---|---|---|---|---|
| `test_config.py` additions | unit | no | Default URL; `postgresql://` rewritten; non-PostgreSQL rejected naming the field without the value; `repr(settings)` hides the password | Req 1 |
| `test_database.py` | unit | no | Engine uses psycopg, `pool_pre_ping` and the connect timeout; the read-only view shares the pool; factory's bind has `postgresql_readonly=True`; `read_only=False` doesn't; `check_database` returns `False` against a closed port and logs one line without the password | Req 2 |
| `test_health.py` existing | unit | no | App starts and `/health` is 200 with no database running | Req 2.5, 8.3 |
| `test_ready.py`* | unit | no | 200 and 503 bodies with a faked check; no error text in the body | Req 8 |
| `test_database_fixture.py` | integration | yes | Seed counts per table; the null-timestamp and null-type readings; sequences past the seeded ids; a row inserted in one test is gone in the next; a write through the read-only factory raises; read-only doesn't stick to a pooled connection; `SELECT 1` through the production engine | Req 2.3, 4.4, 5, 6.6 |
| `test_sql_files.py` | integration (no database) | no | `\restrict` lines dropped, SQL kept as written, other meta-commands refused | Req 4.4 |
| `integration/test_ready.py`* | integration | yes | `/health/ready` is 200 against the test database | Req 8.4 |

All new code passes `mypy --strict`, Ruff and import-linter with no new ignores (Req 9.1).

---

## 13. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| Java's Hibernate `ddl-auto: update` changes the live schema and `schema.sql` drifts | Re-dump when the Java entities change; ADR 0002 notes it. Alembic plus `ddl-auto: validate` ends this later |
| Test databases are created on the same server as the live Java data | Unique prefixed names; the fixture drops only the name it created; data in the live database is never touched |
| `postgresql_readonly` behaviour changes in a SQLAlchemy release | The integration test that expects a write to fail catches it |
| Two test jobs mean two places to keep the Python setup in step | Both use `uv sync --locked`; the steps are copied, not diverged |
| Local PostgreSQL 18 vs CI PostgreSQL 18 minor versions differ | Harmless for a schema this small; the major version is pinned |
