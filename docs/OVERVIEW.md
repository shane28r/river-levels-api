# River Levels API: Project Overview

A Python backend that ingests near real-time river level data from the UK Environment Agency, stores it in PostgreSQL, and serves it through a clean REST API to an existing React frontend.

This document is the plan. It describes what will be built, how it is structured, and why. Code follows in the phases set out at the end.

---

## 1. Purpose

The project has two goals.

1. **A useful service.** Give the React frontend one fast, stable API for river monitoring stations, their latest levels, recent history, and whether each river is low, normal or high against its typical range. The upstream Environment Agency API is open and rich, but it is shaped around linked data rather than a UI, its history window is short, and it has no notion of "has this station just gone high?". This backend owns that.
2. **A demonstration of architecture.** The codebase applies the patterns from *Architecture Patterns with Python* ("Cosmic Python"): domain-driven design, a pure domain model, the repository and unit of work patterns, a service layer, and event-driven handlers. The domain is small enough to read in one sitting and real enough that the patterns earn their place.

Out of scope for now: LLM features, cloud hosting (Azure or otherwise), authentication for end users.

---

## 2. Data source

**Environment Agency Real Time flood-monitoring API**
Base URL: `https://environment.data.gov.uk/flood-monitoring`
Reference: <https://environment.data.gov.uk/flood-monitoring/doc/reference>
Licence: Open Government Licence. No API key needed.

| Upstream endpoint | Used for |
|---|---|
| `GET /id/stations?parameter=level` | Station catalogue (label, river, town, catchment, lat/long, status) |
| `GET /id/stations/{id}` | Station detail including `stageScale` with `typicalRangeLow` / `typicalRangeHigh` |
| `GET /id/measures?parameter=level` | Measures: what is measured at a station, its unit and period |
| `GET /data/readings?latest` | Latest reading for every measure, in one call |
| `GET /id/stations/{id}/readings?since=…` | Backfill of recent readings for one station |

Points the design must respect:

- Readings arrive roughly every 15 minutes and can be late, duplicated or revised.
- The upstream keeps only a limited rolling history, so this service is the long-term store.
- Responses are JSON-LD with `@id` URIs. Those are mapped into plain domain objects at the boundary and never leak inward.
- Fields are sometimes missing or arrive as lists where a single value is expected. The adapter is defensive; the domain is strict.

---

## 3. Architecture

### 3.1 Layers

```
            ┌──────────────────────────────────────────────┐
 Entrypoints│  FastAPI app (HTTP)      CLI / ingest worker  │
            └───────────────┬──────────────────────────────┘
                            │ commands / queries
            ┌───────────────▼──────────────────────────────┐
 Service    │  Message bus · command handlers ·             │
 layer      │  event handlers · Unit of Work (abstract)     │
            └───────────────┬──────────────────────────────┘
                            │ uses
            ┌───────────────▼──────────────────────────────┐
 Domain     │  Station aggregate · Measure · Reading ·      │
            │  TypicalRange · LevelStatus · domain events   │
            └──────────────────────────────────────────────┘
                            ▲ implemented by
            ┌───────────────┴──────────────────────────────┐
 Adapters   │  SQLAlchemy repositories + UoW · ORM mapping · │
            │  EA HTTP client (httpx) · read-model views    │
            └──────────────────────────────────────────────┘
```

**The dependency rule.** Dependencies point inward. The domain imports nothing from the project except itself and nothing from FastAPI, SQLAlchemy or httpx. The service layer depends on the domain and on *abstract* ports (`AbstractUnitOfWork`, `AbstractStationRepository`, `RiverDataSource`). Adapters implement those ports. Entrypoints wire everything together in one composition root (`bootstrap.py`). This rule is enforced in CI with `import-linter`, not left to good intentions.

### 3.2 Patterns, and where each one lives

| Pattern | Where | Why it is here |
|---|---|---|
| Domain model / aggregate | `domain/model.py` | `Station` guards its own rules: a reading must belong to one of its measures, status is derived from its typical range. |
| Value objects | `domain/model.py` | `TypicalRange`, `Reading`, `Location` are immutable and compared by value. |
| Repository | `adapters/repository.py` | The service layer asks for stations by reference; it never sees SQL. A fake in-memory version makes service tests fast. |
| Unit of Work | `service_layer/unit_of_work.py` | One atomic boundary per command. Collects domain events raised by aggregates during the transaction. |
| Service layer | `service_layer/handlers.py` | Use cases such as "sync stations" and "record latest readings", independent of HTTP. |
| Commands and events + message bus | `domain/commands.py`, `domain/events.py`, `service_layer/messagebus.py` | Ingestion is a command; "station went above typical range" is an event. Side effects are handlers, not `if` statements in the ingest loop. |
| Anti-corruption layer | `adapters/environment_agency.py` | Translates EA JSON-LD into domain types and isolates the rest of the code from upstream quirks. |
| CQRS (light) | `views.py` | API reads go through simple SQL queries that return DTOs, not through aggregates. Writes go through the domain. |
| Dependency injection | `bootstrap.py` | One place builds the bus with real or fake adapters. Tests swap them without monkeypatching. |

### 3.3 Two processes, one codebase

- **`api`**: FastAPI app serving the REST API. Read-heavy, uses the views.
- **`worker`**: a small scheduled loop (and an equivalent CLI command) that dispatches `IngestLatestReadings` every 15 minutes and `SyncStations` daily. It goes through the same message bus as everything else.

Both are built from the same image with a different command, and both run under Docker Compose alongside PostgreSQL.

### 3.4 Sync or async

The domain and service layer are plain synchronous Python, as in Cosmic Python, which keeps them simple to read and test. The initial plan is synchronous SQLAlchemy with psycopg 3, with FastAPI running sync endpoints in its thread pool. That is ample for this load. The EA client uses httpx, which offers both sync and async, so moving the adapters to async later does not touch the domain. The decision is recorded as an ADR so the trade-off is visible.

---

## 4. Folder structure

```
river-levels-api/
├── src/
│   └── river_levels/
│       ├── __init__.py
│       ├── config.py                 # pydantic-settings: DB URL, EA base URL, intervals
│       ├── bootstrap.py              # composition root: builds the message bus
│       ├── views.py                  # read side: SQL queries returning DTOs
│       ├── domain/
│       │   ├── model.py              # Station, Measure, Reading, TypicalRange, LevelStatus
│       │   ├── commands.py           # SyncStations, IngestLatestReadings, BackfillStation
│       │   ├── events.py             # StationLevelChanged, ReadingRejected, StationRetired
│       │   └── exceptions.py
│       ├── service_layer/
│       │   ├── messagebus.py
│       │   ├── handlers.py
│       │   └── unit_of_work.py       # AbstractUnitOfWork + SqlAlchemyUnitOfWork
│       ├── adapters/
│       │   ├── orm.py                # SQLAlchemy tables + imperative mapping
│       │   ├── repository.py         # AbstractStationRepository + SqlAlchemy impl
│       │   ├── environment_agency.py # httpx client + mapping to domain
│       │   └── notifications.py      # event sinks (log / alerts table for now)
│       └── entrypoints/
│           ├── api/
│           │   ├── app.py            # FastAPI factory, CORS, error handlers
│           │   ├── routes/           # stations.py, rivers.py, health.py, ingestion.py
│           │   └── schemas.py        # Pydantic v2 response models
│           ├── worker.py             # scheduled ingestion loop
│           └── cli.py                # `river-levels sync-stations`, `ingest`, `backfill`
├── migrations/                       # Alembic
├── tests/
│   ├── unit/                         # domain + service layer with fakes, no DB, no network
│   ├── integration/                  # repositories, UoW, views against real PostgreSQL
│   ├── contract/                     # EA client against recorded fixtures
│   ├── e2e/                          # API over HTTP against the composed stack
│   ├── fixtures/ea/                  # trimmed real EA responses (JSON)
│   └── conftest.py
├── docs/
│   ├── OVERVIEW.md                   # this file
│   └── adr/                          # architecture decision records
├── Dockerfile                        # multi-stage, uv, non-root user
├── docker-compose.yml                # api, worker, db
├── pyproject.toml                    # deps, ruff, mypy, pytest, import-linter config
├── uv.lock
├── Makefile                          # make up / test / lint / migrate
├── .pre-commit-config.yaml
├── .github/workflows/ci.yml
└── README.md
```

`src/` layout means tests run against the installed package, not loose files, which catches packaging mistakes early.

---

## 5. Domain model

### 5.1 Ubiquitous language

| Term | Meaning |
|---|---|
| **Station** | A physical gauging site, identified by the EA `stationReference` (e.g. `E2043`). |
| **Measure** | One time series at a station: a parameter (`level`), a qualifier (`Stage`, `Downstream Stage`), a unit (`mASD`, `mAOD`) and a period (900 s). |
| **Reading** | One value of a measure at one moment. |
| **Typical range** | The station's normal band, `low` to `high`, from the EA stage scale. |
| **Level status** | Where the latest reading sits: `LOW`, `NORMAL`, `HIGH`, or `UNKNOWN` when there is no range or no recent reading. |

### 5.2 Objects

```python
@dataclass(frozen=True)
class TypicalRange:            # value object
    low: Decimal
    high: Decimal              # invariant: low < high

    def classify(self, value: Decimal) -> LevelStatus: ...

@dataclass(frozen=True)
class Reading:                 # value object
    measure_id: str
    taken_at: datetime         # always timezone-aware UTC
    value: Decimal

class Station:                 # aggregate root
    reference: str
    label: str
    river_name: str | None
    town: str | None
    catchment: str | None
    location: Location | None
    typical_range: TypicalRange | None
    measures: dict[str, Measure]
    latest: Reading | None     # the primary stage measure's most recent reading
    status: LevelStatus
    events: list[Event]

    def record(self, reading: Reading) -> None: ...
```

### 5.3 Rules the aggregate enforces

- A reading for a measure the station does not have is rejected (`ReadingRejected` event, not an exception that kills a whole batch).
- Readings older than the current `latest` update history but do not move `latest` or `status`.
- When `status` changes, for example `NORMAL` to `HIGH`, the station raises `StationLevelChanged(reference, previous, current, at)`.
- All timestamps are UTC and timezone-aware. Naive datetimes fail validation at the boundary.

### 5.4 Aggregate boundary

Readings are a high-volume, append-only time series. Loading every reading into a `Station` object would be wasteful, so they are **not** part of the aggregate's in-memory state. The aggregate holds only `latest` and `status`, which is all its invariants need. Readings are persisted through the repository in the same transaction, and history is served by the read side. This trade-off is written up as an ADR.

### 5.5 Events and handlers

| Message | Type | Handler(s) |
|---|---|---|
| `SyncStations` | command | Fetch catalogue from EA, add new stations, update changed ones, mark missing ones retired |
| `IngestLatestReadings` | command | Fetch `/data/readings?latest`, record each against its station |
| `BackfillStation(reference, since)` | command | Fetch a station's recent readings and record them |
| `StationLevelChanged` | event | Write to an `alerts` table; log a structured message |
| `ReadingRejected` | event | Log with the measure id for later inspection |
| `StationRetired` | event | Log |

Notifications are deliberately just a table and a log line for now. The point is that adding email, webhooks or a queue later means adding a handler, not editing ingestion.

---

## 6. Persistence

- **PostgreSQL 16**, schema managed by **Alembic**.
- **SQLAlchemy 2.0 imperative mapping**: tables are declared in `adapters/orm.py` and mapped onto the plain domain classes, so the domain carries no ORM base class or column definitions.

| Table | Notes |
|---|---|
| `stations` | `reference` unique; typical range, location, latest value/time, status, `retired_at` |
| `measures` | `id` (EA notation) PK, FK to station, parameter, qualifier, unit, period |
| `readings` | `(measure_id, taken_at)` primary key, `value NUMERIC`. The composite key makes ingestion idempotent via `INSERT … ON CONFLICT DO NOTHING`. Index supports "latest N for a measure". |
| `alerts` | Status changes from `StationLevelChanged` |
| `ingestion_runs` | Start, end, counts, outcome per run. Makes the worker observable through the API. |

If `readings` grows large, it can move to native range partitioning by month without touching the domain.

---

## 7. REST API

Versioned under `/api/v1`. JSON everywhere. OpenAPI docs generated by FastAPI at `/docs`. CORS configured for the React frontend's origin.

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness: process is up |
| `GET` | `/health/ready` | Readiness: database reachable, last ingestion age |
| `GET` | `/api/v1/stations` | List stations. Filters: `river`, `town`, `status`, `bbox`. Pagination: `limit`, `cursor` |
| `GET` | `/api/v1/stations/{reference}` | Station detail with typical range, latest reading and status |
| `GET` | `/api/v1/stations/{reference}/readings` | Time series. Query: `since`, `until`, `limit` |
| `GET` | `/api/v1/rivers` | Distinct rivers with station counts and how many are high |
| `GET` | `/api/v1/rivers/{name}/stations` | Stations along one river |
| `GET` | `/api/v1/alerts` | Recent status changes. Query: `since`, `status` |
| `GET` | `/api/v1/ingestion/runs` | Recent ingestion runs and their outcomes |
| `POST` | `/api/v1/ingestion/runs` | Trigger an ingestion now. Returns `202 Accepted`. Protected by an API key header |

Conventions:

- **Errors** follow RFC 9457 Problem Details (`application/problem+json`), with domain exceptions mapped in one exception handler.
- **Pagination** is cursor-based with a `next_cursor` field, which stays stable while new readings arrive.
- **Response models** are Pydantic v2 schemas separate from the domain classes, so the API contract can change without touching the domain and the other way round.
- **Caching**: list and detail responses send `Cache-Control` and `ETag` matched to the 15-minute data cadence.

---

## 8. Tooling

| Concern | Choice |
|---|---|
| Language | Python 3.12 |
| Packaging and environments | uv, with `uv.lock` committed |
| Web framework | FastAPI |
| Validation and settings | Pydantic v2, pydantic-settings |
| ORM and migrations | SQLAlchemy 2.0, Alembic |
| Database driver | psycopg 3 |
| HTTP client | httpx, with timeouts and retry with backoff on 5xx and timeouts |
| Lint and format | Ruff (lint and format) |
| Types | mypy `--strict`, Pydantic mypy plugin |
| Architecture rules | import-linter (domain imports nothing outward; adapters are not imported by domain or service layer) |
| Tests | pytest, pytest-cov, respx (httpx mocking), Hypothesis for domain properties |
| Logging | structlog, JSON in containers, readable locally |
| Git hooks | pre-commit running Ruff and mypy |
| Containers | Multi-stage Dockerfile, non-root user, Docker Compose for `api`, `worker`, `db` |
| CI | GitHub Actions |

### CI pipeline (`.github/workflows/ci.yml`)

1. **Lint**: `ruff check`, `ruff format --check`
2. **Types**: `mypy src tests`
3. **Architecture**: `lint-imports`
4. **Unit tests**: no services needed, should take seconds
5. **Integration and e2e tests**: PostgreSQL as a GitHub Actions service container; Alembic migrates to head first
6. **Build**: build the Docker image to prove it builds
7. **Migrations check**: confirm the models and the latest Alembic revision agree

Coverage is reported on each run. The domain and service layer aim for near-full coverage; adapters are covered by integration tests.

---

## 9. Testing strategy

The test suite follows the shape Cosmic Python recommends: most tests are fast and sit at the service layer, with a thin layer of slower tests that prove the real adapters work.

| Layer | What it tests | Dependencies | Speed |
|---|---|---|---|
| **Unit: domain** | `TypicalRange.classify`, `Station.record`, event raising, invariants. Hypothesis checks properties such as "classification is monotonic in the reading value". | None | Milliseconds |
| **Unit: service layer** | Handlers via the message bus with `FakeUnitOfWork`, `FakeRepository` and a `FakeRiverDataSource`. Asserts on outcomes and emitted events, not on mocks being called. | None | Milliseconds |
| **Integration** | SQLAlchemy repository and UoW: round-trips, rollback on error, idempotent reading inserts, view queries. | Real PostgreSQL | Seconds |
| **Contract** | EA client parses recorded real responses, including the awkward ones (missing range, list-valued fields). `respx` stubs the network. | Fixture files | Fast |
| **End-to-end** | A few happy paths over HTTP: ingest from stubbed EA, then read back via the API. | Composed stack | Slowest, fewest |

Rules for the suite:

- No test touches the live EA API. A separate, manually run `make smoke` checks the real upstream.
- Fakes live in `tests/` and implement the same abstract ports as the real adapters, so mypy keeps them honest.
- Every bug fixed gets a test at the lowest layer that can reproduce it.

---

## 10. Roadmap

Each phase ends with something that runs, is tested, and passes CI.

**Phase 0: Foundations**
`pyproject.toml` with uv, Ruff, mypy strict, pytest, import-linter. FastAPI app with `/health`. Dockerfile, Compose with PostgreSQL, Alembic initialised. GitHub Actions pipeline green. README with how to run.

**Phase 1: Domain and persistence**
Domain model, commands and events with unit tests. ORM mapping, repository and Unit of Work with integration tests. First Alembic migration. ADRs for imperative mapping and the aggregate boundary.

**Phase 2: Ingestion**
EA client with contract tests against recorded fixtures. `SyncStations` and `IngestLatestReadings` handlers through the message bus. CLI commands and the worker service in Compose. `ingestion_runs` table.

**Phase 3: Read API for the frontend**
Views and the station, river and readings endpoints. Pydantic response schemas, Problem Details errors, cursor pagination, CORS. E2E tests. Point the React frontend at it.

**Phase 4: Events in action**
`StationLevelChanged` and the `alerts` table and endpoint. Backfill command. Retired station handling.

**Phase 5: Hardening**
Structured logging throughout, readiness checks, HTTP caching headers, retry and circuit-breaking on the EA client, rate limiting on the trigger endpoint, `readings` partitioning if volume warrants it.

**Later, not now:** LLM features, cloud deployment.

---

## 11. Decisions to record as ADRs

1. Imperative SQLAlchemy mapping over declarative, to keep the domain free of ORM code.
2. Readings outside the `Station` aggregate's in-memory state.
3. Synchronous service layer and database access to start.
4. Idempotent ingestion through a composite primary key and `ON CONFLICT DO NOTHING`.
5. Cursor pagination over offset pagination.
6. Light CQRS: views for reads, aggregates for writes.

---

## 12. How this project is built

This project is developed with AI assistance (Claude). The architecture, decisions and trade-offs are mine, and I can explain and defend every part of the code. The ADRs in `docs/adr/` record the reasoning behind each significant choice.
