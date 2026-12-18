# River Levels API

[![CI](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml/badge.svg)](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml)

A Python backend that ingests near real-time river level data from the UK Environment Agency flood-monitoring API, stores it, and serves it through a REST API to a React frontend. 

The full plan is in [docs/OVERVIEW.md](docs/OVERVIEW.md). Each feature is specified in [docs/features/](docs/features/) as requirements, design and tasks before any code is written.

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you if needed.
- `make`

## Quick start

```bash
make install   # create the virtual environment and install dependencies
make run       # start the API with auto-reload on http://localhost:8000
```

Then open <http://localhost:8000/docs> for the interactive API docs, or check <http://localhost:8000/health>.

## Commands

| Command | What it does |
|---|---|
| `make install` | Install runtime and development dependencies from `uv.lock` |
| `make run` | Run the API locally with auto-reload |
| `make lint` | Ruff lint and format check |
| `make format` | Apply Ruff fixes and formatting |
| `make typecheck` | mypy in strict mode |
| `make arch` | import-linter: check the layer rules |
| `make test` | Unit tests with coverage (minimum 90%); no database needed |
| `make test-integration` | Integration tests against PostgreSQL (see [Integration tests](#integration-tests)) |
| `make cov-domain` | Check the domain package is 100% covered (run after `make test`) |
| `make check` | All of the above, in the same order as CI |
| `make hooks` | Install the pre-commit hooks (Ruff and mypy before each commit) |

## Configuration

Settings are read from environment variables prefixed with `RIVER_LEVELS_`, or from a local `.env` file. Copy `.env.example` to `.env` to start. List values are JSON.

| Variable | Default | Meaning |
|---|---|---|
| `RIVER_LEVELS_ENVIRONMENT` | `local` | `local`, `test` or `production` |
| `RIVER_LEVELS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `RIVER_LEVELS_CORS_ORIGINS` | `["http://localhost:5173"]` | Origins allowed to call the API from a browser |
| `RIVER_LEVELS_DATABASE_URL` | `postgresql+psycopg://localhost:5432/river_levels` | The PostgreSQL database to read. Kept secret in logs and reprs. A plain `postgresql://` URL works too |
| `RIVER_LEVELS_DATABASE_CONNECT_TIMEOUT_SECONDS` | `5` | How long a connection attempt waits before giving up |
| `RIVER_LEVELS_CACHE_MAX_AGE_SECONDS` | `300` | `Cache-Control: max-age` on read endpoints; clients revalidate with the `ETag` after it |
| `RIVER_LEVELS_TEST_DATABASE_URL` | none | Integration tests only: the server where they create their throwaway database |

## Database

The data comes from a separate Java ingestor, which loads Environment Agency readings into a PostgreSQL 18 database called `river_levels` and owns its schema. This API only reads that database, through read-only transactions, so PostgreSQL rejects any write it attempts. In production, also give it a database role with only `SELECT` on these tables. See [ADR 0002](docs/adr/0002-read-the-java-schema.md).

To run the API against your local copy, put the full URL, with credentials, in `.env`:

```bash
RIVER_LEVELS_DATABASE_URL=postgresql://postgres:<password>@localhost:5432/river_levels
```

The API starts even when the database is down. `GET /health` reports that the process is up, and `GET /health/ready` returns 200 when the database answers and 503 when it doesn't.

`db/schema.sql` is the ingestor's schema, dumped with `pg_dump --schema-only`. Don't edit it by hand: re-dump it with the command in its header when the Java entities change. `db/seed.sql` is small, hand-written test data; the comment at its top lists the awkward cases it covers.

## Read model

Reads go through `river_levels.views`, not through repositories or the domain `Station` entity. `StationReadModel` is the port with three queries: `list_stations()`, `get_station(reference)` and `daily_max_readings(reference, measure_id, start, end)`. They return immutable DTOs (`StationSummary`, `StationDetail`) built from the domain value objects, and domain `DailyReading`s. `SqlStationReadModel` runs them as plain SQL through the read-only session factory, and `tests.fakes.FakeStationReadModel` stands in for it in tests that don't need PostgreSQL. See [ADR 0003](docs/adr/0003-read-model-dtos.md).

The queries work around the schema as it is: sentinels become `None`, a duplicated reference resolves to the station with the lowest `id`, the daily maximum is computed per measure on UTC days, and a reading counts only when its own `station_id` and its reading type's agree. Bad rows are logged as warnings on the `river_levels.views` logger and skipped, so one bad row never fails a query.

### Performance

The daily query narrows to one station's readings through the existing `station_reading_station_id_index`, so its cost grows with the station's whole history, not the range asked for. This index makes it depend on the range alone. It is not created by this project, which doesn't own the schema; run it by hand on the live database (it doesn't block the ingestor's inserts):

```bash
docker exec <container> psql -U postgres -d river_levels -c "CREATE INDEX CONCURRENTLY IF NOT EXISTS station_reading_station_id_time_stamp_index ON public.station_reading (station_id, time_stamp) INCLUDE (station_reading_type_id, station_reading);"
```

If a concurrent build fails part way, it leaves an `INVALID` index behind, and `IF NOT EXISTS` would then skip it on a rerun. Check with `\d public.station_reading`, and if the index is marked `INVALID`, drop it with `DROP INDEX CONCURRENTLY` and run the command again.

To see which plan PostgreSQL picks for a station, run the daily query as the read model does (replace both `1`s with the station's `id`, and the measure with one of its measure ids):

```bash
docker exec <container> psql -U postgres -d river_levels -c "EXPLAIN (ANALYZE, BUFFERS) SELECT (r.time_stamp AT TIME ZONE 'UTC')::date AS day, t.measure, max(r.station_reading) FROM public.station_reading r JOIN public.station_reading_type t ON t.id = r.station_reading_type_id WHERE r.station_id = 1 AND t.station_id = 1 AND t.measure IN ('<measure id>') AND r.time_stamp >= now() - interval '365 days' AND r.time_stamp < now() AND r.station_reading NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8) GROUP BY (r.time_stamp AT TIME ZONE 'UTC')::date, t.measure ORDER BY day, t.measure COLLATE \"C\";"
```

Look for an index scan or bitmap index scan on `station_reading`, not a `Seq Scan`.

## API

Endpoints live under `/api/v1`. The interactive docs at `/docs` show every schema, with examples. Responses use snake_case field names, and every field is always present, with `null` when the database has no value.

| Method and path | Returns |
|---|---|
| `GET /api/v1/stations` | Every station, ordered by reference, with its location and a short list of its measures |
| `GET /api/v1/stations/{reference}` | One station in full: details, typical range and every measure. The reference is matched exactly, including case |

```bash
curl -s http://localhost:8000/api/v1/stations
```

Trimmed to two of the stations:

```json
{
  "stations": [
    {
      "reference": "T1001",
      "label": "Millbrook Weir",
      "location": {"latitude": 51.5, "longitude": -0.12},
      "measures": [
        {"id": "T1001-flow--i-15_min-m3_s", "parameter": "flow", "qualifier": null},
        {"id": "T1001-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
      ]
    },
    {
      "reference": "T1003",
      "label": "Hollow Lane",
      "location": null,
      "measures": [
        {"id": "T1003-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
      ]
    }
  ]
}
```

```bash
curl -s http://localhost:8000/api/v1/stations/T1001
```

Trimmed to one of the station's two measures:

```json
{
  "reference": "T1001",
  "label": "Millbrook Weir",
  "town": "Millbrook",
  "river_name": "River Test",
  "ea_area": "Thames",
  "ea_region": "South East",
  "location": {"latitude": 51.5, "longitude": -0.12},
  "typical_range": {"low": 0.2, "high": 1.5},
  "measures": [
    {
      "id": "T1001-level-stage-i-15_min-mASD",
      "parameter": "level",
      "qualifier": "Stage",
      "datum_type": "mASD",
      "period_seconds": 900,
      "unit": "mASD",
      "value_type": "instantaneous"
    }
  ]
}
```

Both endpoints also answer `HEAD`, with the same status and headers as `GET` and no body.

Both endpoints send a strong `ETag` and `Cache-Control: public, max-age=300`. Send the tag back in `If-None-Match` to get `304 Not Modified` with no body when nothing has changed. The data is read fresh on every request; nothing is cached in the process.

### Errors

Every error is an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) Problem Details body, served as `application/problem+json` (see [ADR 0004](docs/adr/0004-problem-details.md)):

```bash
curl -s http://localhost:8000/api/v1/stations/NOPE
```

```json
{
  "type": "/problems/station-not-found",
  "title": "Station not found",
  "status": 404,
  "detail": "No station with reference 'NOPE'",
  "instance": "/api/v1/stations/NOPE"
}
```

| Status | `type` | When |
|---|---|---|
| 404 | `/problems/station-not-found` | No station has the reference |
| 404, 405 | `about:blank` | No such path (including a trailing slash, which is not redirected), or a method other than `GET` or `HEAD` |
| 422 | `/problems/validation-error` | A parameter is invalid; the `errors` member lists each one |
| 503 | `/problems/service-unavailable` | The database can't be reached; retry after the `Retry-After` seconds |
| 500 | `about:blank` | Anything unexpected; the details are logged on the server, never sent |

### From the Java API

| Java | This API |
|---|---|
| `GET /station` | `GET /api/v1/stations` (wrapped in `{"stations": [...]}`; `location` is `null`, not `0.0`, when missing) |
| `GET /station/{reference}` | `GET /api/v1/stations/{reference}` (`404` problem for an unknown station, not `500`; `typical_range` is `null`, not `-1`, when missing) |
| `GET /station/{reference}/readingtypes` | Part of `GET /api/v1/stations/{reference}`, as `measures` |
| `GET /station/{reference}/dailyreadings` | Not yet: the daily readings endpoint is the next feature |

## Integration tests

Integration tests live in `tests/integration/` and need a PostgreSQL server. Each run creates a database called `river_levels_test_<random>`, loads `db/schema.sql` and `db/seed.sql` into it, runs every test inside a transaction that is rolled back, and drops that database at the end. It never touches any other database, so it is safe to point at the server that holds your real data.

1. Set `RIVER_LEVELS_TEST_DATABASE_URL` in `.env` to a maintenance database on the server, such as `postgres`:

   ```bash
   RIVER_LEVELS_TEST_DATABASE_URL=postgresql://postgres:<password>@localhost:5432/postgres
   ```

   The user only needs the right to create and drop its own databases (`CREATEDB`). The default `postgres` user has it.

2. Run `make test-integration`.

If the server can't be reached, the tests fail with a message naming the setting; they are never skipped. No `psql` client is needed: the tests load the SQL files themselves. CI runs the same tests against a `postgres:18` service container.

If a run is killed before it finishes, a `river_levels_test_*` database can be left behind. List and drop leftovers with (for a server in Docker; otherwise run the SQL in any client):

```bash
docker exec <container> psql -U postgres -Atc "SELECT format('DROP DATABASE %I;', datname) FROM pg_database WHERE datname LIKE 'river\_levels\_test\_%'"
```

Check the list, then run the `DROP DATABASE` lines it prints.

## Project layout

```
src/river_levels/
├── domain/          # entities, value objects and domain errors: no framework imports
├── service_layer/   # use cases, message bus, unit of work
├── adapters/        # database and Environment Agency API implementations
├── views/           # read model: station queries returning DTOs (light CQRS)
├── entrypoints/api/ # FastAPI app, routes and response schemas
└── config.py        # settings
```

Dependencies point inward: `entrypoints` → `service_layer` / `adapters` / `views` → `domain`. import-linter enforces this in CI. It also keeps the read model's DTOs, port and row mapping free of SQLAlchemy, FastAPI and Pydantic, and lets entrypoints reach the database only through `adapters` or `views`.

## Roadmap

- [x] Phase 0: project skeleton, tooling and CI
- [x] Phase 1a: domain model (decisions recorded in [docs/adr/](docs/adr/))
- [ ] Phase 1b: persistence (database connection, test setup and the station read model done)
- [ ] Phase 2: ingestion from the Environment Agency
- [ ] Phase 3: read API for the frontend (station endpoints done)
- [ ] Phase 4: events and alerts
- [ ] Phase 5: hardening

## How this project is built

This project is developed with AI assistance (Claude). The plan, feature specs and design decisions are in [docs/](docs/).
