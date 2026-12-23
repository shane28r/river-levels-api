# River Levels API

[![CI](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml/badge.svg)](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml)

A Python backend that ingests near real-time river level data from the UK Environment Agency flood-monitoring API, stores it, and serves it through a REST API to a React frontend. 

The full plan is in [docs/OVERVIEW.md](docs/OVERVIEW.md). Each feature is specified in [docs/features/](docs/features/) as requirements, design and tasks before any code is written.

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you if needed.
- `make`
- [Docker](https://docs.docker.com/get-docker/), only to build the [Docker image](#docker-image)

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
| `RIVER_LEVELS_BUILD_VERSION` | none | The version `/health` and the OpenAPI document report. Set inside the Docker image, so leave it alone; without it they report the version in `pyproject.toml` |
| `RIVER_LEVELS_CORS_ORIGINS` | `["http://localhost:5173"]` | Origins allowed to call the API from a browser |
| `RIVER_LEVELS_DATABASE_URL` | `postgresql+psycopg://localhost:5432/river_levels` | The PostgreSQL database to read. Kept secret in logs and reprs. A plain `postgresql://` URL works too |
| `RIVER_LEVELS_DATABASE_CONNECT_TIMEOUT_SECONDS` | `5` | How long a connection attempt waits before giving up |
| `RIVER_LEVELS_CACHE_MAX_AGE_SECONDS` | `300` | `Cache-Control: max-age` on read endpoints; clients revalidate with the `ETag` after it |
| `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS` | `1827` | The longest range, in days counting both ends, that one daily readings request may ask for. At least `365`, so the default range always fits |
| `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS` | `300` | How long the station search uses its in-memory index before reloading it from the database. `0` reloads on every search |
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

Reads go through `river_levels.views`, not through repositories or the domain `Station` entity. `StationReadModel` is the port with four queries: `list_stations()`, `list_searchable_stations()`, `get_station(reference)` and `daily_max_readings(reference, measure_id, start, end)`. They return immutable DTOs (`StationSummary`, `SearchableStation`, `StationDetail`) built from the domain value objects, and domain `DailyReading`s. `SqlStationReadModel` runs them as plain SQL through the read-only session factory, and `tests.fakes.FakeStationReadModel` stands in for it in tests that don't need PostgreSQL. See [ADR 0003](docs/adr/0003-read-model-dtos.md).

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
| `GET /api/v1/stations/{reference}/readings/daily` | The highest value of each of the station's measures on each UTC day in a range, grouped by measure |
| `GET /api/v1/search/stations?q=<text>` | Stations matching a few typed characters of their name, river, town or reference, best match first, for an autocomplete box |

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

### Daily readings

`GET /api/v1/stations/{reference}/readings/daily` takes three optional query parameters:

| Parameter | Meaning |
|---|---|
| `start` | First UTC day, `YYYY-MM-DD`, inclusive |
| `end` | Last UTC day, `YYYY-MM-DD`, inclusive, at most `9999-12-30` |
| `measure` | One of the station's measure ids, matched exactly. Leave it out for every measure |

With neither date, the range is the last 365 days up to today (UTC). With only `start`, `end` is 364 days later; with only `end`, `start` is 364 days earlier, so a default range is always 365 days counting both ends. A range may cover at most `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS` days (1827, five years, unless configured). The response echoes the `start` and `end` it used. Dates only: a time of day or a Unix timestamp is a `422`. So is a parameter given twice or one the endpoint doesn't know (such as a misspelt `strat`), so a bad or mistyped date is never silently replaced by a default. See [ADR 0005](docs/adr/0005-daily-readings-dates.md).

```bash
curl -s "http://localhost:8000/api/v1/stations/T1001/readings/daily?start=2026-12-01&end=2026-12-02"
```

```json
{
  "reference": "T1001",
  "start": "2026-12-01",
  "end": "2026-12-02",
  "measures": [
    {
      "id": "T1001-flow--i-15_min-m3_s",
      "parameter": "flow",
      "qualifier": null,
      "unit": "m3/s",
      "readings": [{"date": "2026-12-01", "max_value": 12.5}]
    },
    {
      "id": "T1001-level-stage-i-15_min-mASD",
      "parameter": "level",
      "qualifier": "Stage",
      "unit": "mASD",
      "readings": [
        {"date": "2026-12-01", "max_value": 0.9},
        {"date": "2026-12-02", "max_value": 0.4}
      ]
    }
  ]
}
```

Every measure of the station is listed, in the station's order, each with its own unit, so level and flow never mix. A measure with no readings in the range has an empty `readings` list, and days with no readings are left out.

### Station search

`GET /api/v1/search/stations` takes two query parameters:

| Parameter | Meaning |
|---|---|
| `q` | Required. Part of a station's name, river or town, or the start of its reference. 2 to 100 characters after trimming, with at least one letter or digit and no control characters |
| `limit` | Optional. The most results to return, a whole number from 1 to 25. Defaults to 10 |

```bash
curl -s "http://localhost:8000/api/v1/search/stations?q=wye&limit=2"
```

```json
{
  "query": "wye",
  "limit": 2,
  "total": 2,
  "results": [
    {
      "reference": "T1009",
      "label": "Wyebridge",
      "town": "Hay",
      "river_name": "River Wye",
      "location": {"latitude": 52.07, "longitude": -3.13},
      "measures": [
        {"id": "T1009-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
      ],
      "matched_on": "label"
    },
    {
      "reference": "T1007",
      "label": "Ross-on-Wye",
      "town": "Ross-on-Wye",
      "river_name": "River Wye",
      "location": {"latitude": 51.91, "longitude": -2.59},
      "measures": [
        {"id": "T1007-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}
      ],
      "matched_on": "label"
    }
  ]
}
```

`query` is the text searched for, trimmed with runs of spaces collapsed, so a client can drop a response to an older query. `total` counts every match before `limit`, so a client can show "8 of 42". `matched_on` names the field the best match was in: `reference`, `label`, `town` or `river_name`. No match is a `200` with an empty `results` list.

**Matching.** Case is ignored. Names are split into words at anything that isn't a letter or digit, so `Ross-on-Wye` is `ross on wye` and `St Mary's Bridge` is `st mary s bridge`; `q` is split the same way. Each word of `q` must start a word of the label, town or river name, or start the reference: `upon` finds Kingston upon Thames, `ton` doesn't find Kingston, and `wye ross` finds only the station at Ross-on-Wye on the River Wye. Every character is literal; there are no wildcards. Area, region and measures aren't searched.

**Ranking**, best first: the reference equals `q`; the label starts with `q`; every word of `q` starts a word of the label; every word starts a word of the town, or of the river name; the reference starts with `q`; any other match. Ties are ordered by label ignoring case, then by reference.

**Caching.** Searches don't query the database. Each API process keeps an in-memory index of every station's searchable fields, loaded on the first search and reloaded once it is older than `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS` (300). While one request reloads it, the others use the previous copy. If a reload can't reach the database, the previous copy keeps being served, a warning is logged, and the next attempt waits 30 seconds; with no copy yet, the search is a `503`. A new station can therefore take up to the time to live, plus the client's `max-age`, to appear: ten minutes with the defaults. See [ADR 0006](docs/adr/0006-search-in-memory-index.md).

**Speed.** `scripts/search_benchmark.py` times the index build and the search. With `--live` it loads the stations from `RIVER_LEVELS_DATABASE_URL`:

```bash
uv run python scripts/search_benchmark.py --live
```

Against the full station set: index build _to be measured_, search p95 _to be measured_ (target: under 20 ms).

### HTTP behaviour

Every `/api/v1` endpoint also answers `HEAD`, with the same status and headers as `GET` and no body.

Every `/api/v1` endpoint sends a strong `ETag` and `Cache-Control: public, max-age=300`. A daily readings request with no dates covers the 365 days up to today, so its `max-age` is cut short at midnight UTC, when that range moves on. Send the tag back in `If-None-Match` to get `304 Not Modified` with no body when nothing has changed. The station and daily readings endpoints read the database on every request; only the station search keeps data in the process (see [Station search](#station-search)).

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
| 404 | `/problems/measure-not-found` | The station has no measure with the `measure` id |
| 404, 405 | `about:blank` | No such path (including a trailing slash, which is not redirected), or a method other than `GET` or `HEAD` |
| 422 | `/problems/validation-error` | A parameter is invalid, repeated or unknown, the date range is reversed or too long, or a search `q` or `limit` is out of bounds; the `errors` member lists each problem |
| 503 | `/problems/service-unavailable` | The database can't be reached; retry after the `Retry-After` seconds |
| 500 | `about:blank` | Anything unexpected; the details are logged on the server, never sent |

### From the Java API

| Java | This API |
|---|---|
| `GET /station` | `GET /api/v1/stations` (wrapped in `{"stations": [...]}`; `location` is `null`, not `0.0`, when missing) |
| `GET /station/{reference}` | `GET /api/v1/stations/{reference}` (`404` problem for an unknown station, not `500`; `typical_range` is `null`, not `-1`, when missing) |
| `GET /station/{reference}/readingtypes` | Part of `GET /api/v1/stations/{reference}`, as `measures` |
| `GET /station/{reference}/dailyreadings` | `GET /api/v1/stations/{reference}/readings/daily` (`YYYY-MM-DD` UTC dates, not instants; grouped by measure instead of one maximum across every measure; `422` for a bad date or range, not ignored; the limit in the error matches the real one) |

### Trying it with Bruno

[`api-collection/`](api-collection/) is a [Bruno](https://www.usebruno.com/) collection with a request for every endpoint and the main error cases, each with assertions. Install the app with `brew install --cask bruno` and the CLI with `npm install -g @usebruno/cli`, start the API with `make run`, then:

```bash
cd api-collection
bru run -r
```

See [api-collection/README.md](api-collection/README.md) for opening it in the app and pointing it at another station.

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

## Docker image

### Build and run it

```bash
docker build --provenance=false --sbom=false --build-arg BUILD_VERSION=local -t river-levels-api .
docker run --rm -p 8000:8000 \
  -e RIVER_LEVELS_DATABASE_URL='postgresql://postgres:<password>@host.docker.internal:5432/river_levels' \
  river-levels-api
```

It serves the API on port 8000, as a non-root user, and takes the settings under [Configuration](#configuration). Inside a container `localhost` is the container itself, so a database on your Mac is `host.docker.internal`. The image holds no `.env` file or password.

`GET /health` shows which build is running, such as `"version": "0.1.0-42"`.

### Tags

Every merge to `main` that passes the checks publishes an ARM image to `river-levels/api` in Amazon ECR. Pull requests build and check the image, but don't publish it.

| Tag | Moves? | Meaning |
|---|---|---|
| `0.1.0-42` | No | The version in `pyproject.toml`, and the CI run that built it. The one to quote and promote |
| `sha-3f2a1c9` | No | The commit it was built from |
| `latest` | On every merge | The newest build that passed the checks |
| `stable` | Only by Promote | The build a server should run |

The CI run's summary page lists the tags it published. Build numbers have gaps, because pull requests and branches use them too. See [ADR 0007](docs/adr/0007-image-tags-and-promotion.md).

### Bump the version

Change `version` in `pyproject.toml` in the pull request: patch for a fix, minor for a feature, major for a breaking API change. It must be three numbers. Then run `uv lock` and commit both files, because `uv.lock` records the version too and CI fails if they differ. If you forget to bump it, the build number still makes the tag new.

### Promote and roll back

1. On GitHub, open **Actions**, then **Promote**, then **Run workflow**.
2. Leave the branch as `main`, type the version and build, such as `0.1.0-42`, and run it.

`stable` moves to that image, with nothing rebuilt. The summary shows which version was `stable` before. To roll back, run it again with that one. An unknown version fails and leaves `stable` where it was.

### GitHub settings

| Setting | Where | Value |
|---|---|---|
| `AWS_ACCOUNT_ID` | **Settings → Secrets and variables → Actions**, as a repository secret | The 12-digit AWS account number |

No AWS key is stored. GitHub logs in for a short time through a role that only this repository's `main` branch can use. The role and the image repository are set up in the separate `river-levels-infra` repository, which has to be applied first.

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

Dependencies point inward: `entrypoints` → `service_layer` / `adapters` / `views` → `domain`. import-linter enforces this in CI. It also keeps the read model's DTOs, port, row mapping and station search free of SQLAlchemy, FastAPI and Pydantic, and lets entrypoints reach the database only through `adapters` or `views`.

## Roadmap

- [x] Phase 0: project skeleton, tooling and CI
- [x] Phase 1a: domain model (decisions recorded in [docs/adr/](docs/adr/))
- [ ] Phase 1b: persistence (database connection, test setup and the station read model done)
- [ ] Phase 2: ingestion from the Environment Agency
- [ ] Phase 3: read API for the frontend (station, daily readings and station search endpoints done)
- [ ] Phase 4: events and alerts
- [ ] Phase 5: hardening

## How this project is built

This project is developed with AI assistance (Claude). The plan, feature specs and design decisions are in [docs/](docs/).
