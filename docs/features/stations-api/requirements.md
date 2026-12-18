# Requirements: Stations API

**Feature:** `stations-api`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-18.
**Source:** `docs/PORT_PLAN.md`, Feature 4, and `docs/OVERVIEW.md` section 7
**Builds on:** `station-read-model` (feature 3), merged
**Java reference:** `river-levels-api/.../station/StationController.java`, `StationRecord.java`, `StationListRecord.java`, `StationReadingTypeRecord.java`, `StationReadingTypeShortRecord.java`, and their tests

## Introduction

This feature puts the first HTTP endpoints on top of the station read model from feature 3:

- `GET /api/v1/stations` lists every station.
- `GET /api/v1/stations/{reference}` returns one station in full, with its typical range and all of its measures.

The endpoints read through the `StationReadModel` port and never touch SQL. Their response bodies are Pydantic schemas of their own, mapped from the read model DTOs, so the HTTP contract can change without touching the domain or the read model, and the other way round.

The feature also sets up the pieces every later endpoint shares: wiring the read model in the app lifespan, a dependency that tests can replace with `tests.fakes.FakeStationReadModel`, and errors returned as RFC 9457 Problem Details from one place. Feature 5 (`daily-readings-api`) reuses all of them.

The Java API answers the same questions, with faults that this feature fixes rather than copies:

- An unknown station gives a `500` (an unhandled `NoSuchElementException`), not a `404`.
- The list is cached in a controller field on first call and never refreshed, so new stations never appear until a restart.
- Missing values come back as sentinels: `-1` for the typical range and `0.0` for latitude and longitude.
- Detail and measures are two endpoints (`/station/{reference}` and `/station/{reference}/readingtypes`), so a client needs two round trips for one station.
- Every endpoint repeats `@CrossOrigin` with any origin allowed.

### In scope

- `GET /api/v1/stations` and `GET /api/v1/stations/{reference}`
- Pydantic v2 response schemas for both, separate from the domain and the read model DTOs
- Building `SqlStationReadModel` from the read-only session factory in the app lifespan, and giving routes the `StationReadModel` port through a dependency
- RFC 9457 Problem Details (`application/problem+json`) for every error response under `/api/v1`: `404` for an unknown station or path, `422` for a bad request, `503` when the database can't be reached, `500` for anything else
- CORS for the React frontend's origins, from settings (already in place; this feature checks it covers the new endpoints)
- `ETag` and `Cache-Control` on both endpoints, with `304 Not Modified` for a matching `If-None-Match` (optional *)
- OpenAPI documentation of both endpoints and their error responses
- API tests against the fake read model, and one end-to-end test per endpoint against the seeded PostgreSQL database

### Out of scope (later features or never)

- Daily readings (feature 5)
- Filters (`river`, `town`, `status`, `bbox`), pagination, rivers, alerts (later OVERVIEW work)
- Latest reading and level status per station (later OVERVIEW work: needs a new read model query)
- Keeping Java's paths (`/station`, `/station/{reference}/readingtypes`): Shane decided on `/api/v1` only, with the React frontend updated to match
- Changing the React frontend itself (separate repository)
- Authentication and rate limiting (the API is read-only and public)
- Caching query results in the process (Java's never-refreshed cache is not copied)
- Any change to the read model's queries or the database

---

## Requirements

### Requirement 1: List stations

**User story:** As the React frontend, I want every station with its location and a short list of its measures in one request, so that I can draw the map and the station picker straight away.

**Acceptance criteria**

1. WHEN a client sends `GET /api/v1/stations` THEN the API SHALL respond `200` with a JSON body holding every station that `StationReadModel.list_stations()` returns, in the same order (by reference).
2. Each station in the list SHALL hold its `reference`, `label`, `location` and `measures`.
3. `location` SHALL be an object with `latitude` and `longitude`, or `null` when the station has none. The API SHALL never send `0.0` as a stand-in for a missing location.
4. Each entry in `measures` SHALL hold the measure's `id`, `parameter` and `qualifier` (`qualifier` may be `null`). A station with no measures SHALL be listed with an empty `measures` array.
5. The list SHALL be wrapped in an object (for example `{"stations": [...]}`), not sent as a bare array, so that later fields such as `next_cursor` can be added without breaking clients (Decision 2).
6. WHEN the database holds no stations THEN the API SHALL respond `200` with an empty list.
7. The endpoint SHALL call the read model once per request and SHALL NOT keep the list in the process between requests.

### Requirement 2: Get one station

**User story:** As the React frontend, I want one station's full details, its typical range and all of its measures from one request, so that I can show the station page without a second call for its reading types.

**Acceptance criteria**

1. WHEN a client sends `GET /api/v1/stations/{reference}` for a station that exists THEN the API SHALL respond `200` with that station's `reference`, `label`, `town`, `river_name`, `ea_area`, `ea_region`, `location`, `typical_range` and `measures`.
2. `town`, `river_name`, `ea_area` and `ea_region` SHALL be `null` when the read model has none, never an empty string.
3. `typical_range` SHALL be an object with `low` and `high`, or `null` when the station has none. The API SHALL never send `-1` as a stand-in.
4. `location` SHALL follow Requirement 1.3.
5. Each entry in `measures` SHALL hold the measure's `id`, `parameter`, `qualifier`, `datum_type`, `period_seconds`, `unit` and `value_type`, in the read model's order. Missing values SHALL be `null`.
6. This endpoint SHALL replace Java's `/station/{reference}/readingtypes`: there SHALL be no separate measures endpoint.
7. The `reference` SHALL be matched exactly as given, including case. The API SHALL NOT trim or change it before passing it to the read model.
8. WHEN the reference contains characters that need percent-encoding in a URL path THEN the API SHALL decode it once and look up the decoded value.

### Requirement 3: Unknown station

**User story:** As a client, I want a clear `404` when I ask for a station that doesn't exist, so that I can tell a wrong reference apart from a server fault (Java returns `500`).

**Acceptance criteria**

1. WHEN the read model raises `StationNotFoundError` THEN the API SHALL respond `404` with a Problem Details body (Requirement 4).
2. The body's `detail` SHALL name the reference that wasn't found.
3. The response SHALL NOT include a stack trace, SQL, or any database detail.
4. The `404` SHALL be produced by one exception handler that maps domain exceptions to statuses, not by `try`/`except` in each route, so that feature 5 can reuse it (it adds `MeasureNotFoundError`).

### Requirement 4: Errors as Problem Details

**User story:** As a client developer, I want every error from the API in one documented format, so that the frontend can handle errors in one place.

**Acceptance criteria**

1. Every error response under `/api/v1` SHALL have the media type `application/problem+json` and a body with at least `type`, `title`, `status` and `detail`, as RFC 9457 defines them. `instance` SHALL be the request path.
2. WHEN a path under `/api/v1` matches no route THEN the API SHALL respond `404` as Problem Details.
3. WHEN a request uses a method other than `GET` (or `HEAD` and `OPTIONS` where FastAPI and CORS provide them) THEN the API SHALL respond `405` as Problem Details.
4. WHEN request validation fails THEN the API SHALL respond `422` as Problem Details, with the individual errors in an `errors` extension member. This feature has no query parameters, but feature 5 does and reuses this.
5. WHEN the read model can't reach the database THEN the API SHALL respond `503` as Problem Details, and SHALL NOT include the host, port, user, password or driver error text. The failure SHALL be logged on the server, without the password.
6. WHEN any other unexpected exception reaches the API THEN it SHALL respond `500` as Problem Details with a generic `detail`, and SHALL log the exception with its traceback on the server.
7. Each kind of problem SHALL have its own stable `type`, so that a client can tell "station not found" from "no such path" without reading `detail` (Decision 3).
8. `/health` and `/health/ready` SHALL keep their current behaviour and bodies. `/health/ready` keeps returning its own `503` body, not Problem Details.
9. The OpenAPI document SHALL describe the Problem Details schema and list it on each endpoint's error responses.

### Requirement 5: Response schemas and JSON shape

**User story:** As a maintainer, I want the HTTP contract defined by its own schemas, so that changing the domain or the read model can't silently change what clients receive.

**Acceptance criteria**

1. The response bodies SHALL be Pydantic v2 models in `entrypoints/api/`, separate from the domain types and the read model DTOs. The domain and `views` SHALL NOT import Pydantic or FastAPI (already enforced by import-linter).
2. Each schema SHALL be built from its DTO by an explicit mapping, so that adding a field to a DTO doesn't add it to the response.
3. JSON field names SHALL use snake_case, matching the Python names and the OpenAPI document (Decision 1).
4. Every field SHALL always be present in the response, with `null` for a missing value, rather than left out.
5. Measured values and coordinates SHALL be JSON numbers (ADR 0001).
6. The response schemas SHALL reject extra fields and SHALL be immutable, so that a route can't add a field by mistake.

### Requirement 6: Wiring the read model

**User story:** As a maintainer, I want routes to depend on the read model port, not on SQL, so that API tests run fast against the fake and the SQL implementation can change freely.

**Acceptance criteria**

1. WHEN the app starts THEN its lifespan SHALL build one `SqlStationReadModel` from the read-only session factory, and share it for the app's lifetime.
2. Routes SHALL get the read model through a FastAPI dependency typed as `StationReadModel`, the port, not `SqlStationReadModel`.
3. Tests SHALL be able to replace that dependency with `FakeStationReadModel`, without a database.
4. The app SHALL still start, and `/health` still answer, when the database is down (no connection at startup).
5. Routes SHALL be plain `def` functions, so that FastAPI runs the blocking read model calls in its thread pool, rather than blocking the event loop.
6. Import-linter SHALL keep passing: the entrypoints import neither SQLAlchemy nor psycopg directly.

### Requirement 7: CORS

**User story:** As the React frontend, I want my browser to be allowed to call the new endpoints from my origin, and other origins refused, so that the site works and the API isn't opened to everyone.

**Acceptance criteria**

1. WHEN a request comes from an origin in `RIVER_LEVELS_CORS_ORIGINS` THEN the response SHALL carry `Access-Control-Allow-Origin` with that origin, on the new endpoints as well as on errors from them.
2. WHEN a request comes from any other origin THEN the response SHALL NOT carry `Access-Control-Allow-Origin`.
3. A preflight `OPTIONS` request from an allowed origin for `GET` SHALL succeed.
4. WHEN caching headers are on (Requirement 8) THEN `ETag` SHALL be listed in `Access-Control-Expose-Headers`, so that the browser lets the frontend read it.
5. The allowed origins SHALL come from settings only. There SHALL be no `*` default.

### Requirement 8: HTTP caching (optional *)

**User story:** As the React frontend, I want to revalidate the station list cheaply, so that repeat visits are fast while new stations still appear (Java caches the list forever).

**Acceptance criteria**

1. Both endpoints SHALL send an `ETag` computed from the response body, so that the same data always gives the same tag and any change gives a new one.
2. WHEN a request's `If-None-Match` matches the current `ETag` THEN the API SHALL respond `304 Not Modified` with no body.
3. Both endpoints SHALL send `Cache-Control: public, max-age=<seconds>`, with the number of seconds from a setting (`RIVER_LEVELS_CACHE_MAX_AGE_SECONDS`) defaulting to 300, well inside the 15-minute data cadence.
4. Error responses SHALL NOT carry an `ETag`, and SHALL send `Cache-Control: no-store`.
5. The tag SHALL be recomputed on every request from fresh data. Nothing SHALL be cached in the process.

### Requirement 9: Testing

**User story:** As a maintainer, I want the endpoints tested fast in isolation and once against the real database, so that the contract is pinned and the wiring is proven.

**Acceptance criteria**

1. API tests SHALL use `FakeStationReadModel` through the dependency override, with no database, and SHALL run in `make test`.
2. They SHALL cover at least: a full list, an empty list, a station with no measures, a station with no location and no typical range, a full detail with every field, an unknown reference (`404` Problem Details), an unknown path, a wrong method, a database failure (`503`, no connection details in the body), an unexpected failure (`500`), and CORS for an allowed and a refused origin.
3. A test SHALL check the exact JSON of one list entry and one detail, field for field, so that an accidental contract change fails a test.
4. One end-to-end test per endpoint SHALL run against the seeded PostgreSQL database through the real lifespan wiring, marked `integration`, and SHALL use the expectations in `tests/integration/views/seed_data.py`.
5. A test SHALL check that the OpenAPI document lists both endpoints with their `200` and Problem Details responses (optional *).
6. When Requirement 8 is built, tests SHALL cover the `ETag`, a `304` on a match, a `200` on a mismatch, and no `ETag` on errors.

### Requirement 10: Quality gates and documentation

**User story:** As a maintainer, I want this feature to meet the same bar as the rest of the code, so that the project stays consistent.

**Acceptance criteria**

1. All new code SHALL pass `mypy --strict`, Ruff and `lint-imports` with the existing configuration and no new blanket ignores.
2. `make check` SHALL still pass without a database, with overall coverage at or above 90% and the domain at 100%. `make test-integration` SHALL pass against PostgreSQL 18.
3. The README SHALL list the new endpoints with an example `curl` and response, and say how they replace the Java paths.
4. `docs/PORT_PLAN.md` SHALL be corrected if this feature finds anything that differs from it.
5. Any ADR the design calls for (for example on the error format) SHALL be added to `docs/adr/`.
6. Changes to the `Makefile`, `.github/workflows/ci.yml` and `.pre-commit-config.yaml`, if any, SHALL be supplied as files for Shane to copy.

---

## Decisions (Shane, 2026-12-18, all draft choices accepted)

1. **snake_case JSON.** Field names match the Python names (`river_name`, `typical_range`, `period_seconds`). Java sent camelCase (`stationReference`, `riverName`), so the frontend changes field names as well as paths. The alternative is camelCase through Pydantic aliases, which keeps the frontend's names closer to today's but makes the Python and JSON names differ.
2. **Wrapped list.** `{"stations": [...]}` rather than a bare array, so pagination can add `next_cursor` later without a breaking change.
3. **Problem `type` values.** A stable relative URI per kind of problem, such as `/problems/station-not-found`, with `about:blank` for plain HTTP errors (`404` no route, `405`, `500`), as RFC 9457 allows. A small page per problem type is not built now.
4. **Database down is `503`, not `500`.** It tells clients and monitoring the fault is temporary. The design decides how the read model reports "database unavailable" without the entrypoints importing SQLAlchemy (most likely a small exception type in `views` or `adapters`).
5. **HTTP caching is optional.** It is marked `*`, following PORT_PLAN; it is small, so the recommendation is to build it.
6. **Nested `location` and `typical_range`.** Objects that are `null` together, rather than flat `lat`/`lon`/`typical_range_low` fields that could be half missing. This matches the read model's "either sentinel means missing" rule.
