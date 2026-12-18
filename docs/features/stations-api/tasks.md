# Implementation Plan: Stations API

**Feature:** `stations-api`
**Stage:** 3 of 3 (Implementation Planning). Approved 2026-12-18.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-18

Tasks marked with `*` are optional. Each task says which requirements it covers (`R4.5` means Requirement 4, criterion 5) and which tasks must come first. Work happens on `feature/stations-api`, branched from `main` at `aa7f8f2` (features 1 to 3 merged). Nothing is committed or pushed until Shane says so. Shane prefers one squashed commit per feature.

Checks run in the cloud container and the files are copied to the repo, as for earlier features. The end-to-end tests need the container's own PostgreSQL 18 (from conda-forge through micromamba, as in project memory); Shane then runs `make test-integration` once on the Mac. No `Makefile`, `ci.yml` or pre-commit changes are expected.

```mermaid
graph LR
  T1[1 unavailable error] --> T2[2 SQL translation]
  T1 --> T5[5 problems]
  T3[3 schemas] --> T4[4 schema tests]
  T5 --> T6[6 500 middleware]
  T1 --> T7[7 dependency + lifespan]
  T3 --> T8[8 routes + app]
  T6 --> T8
  T7 --> T8
  T8 --> T9[9 API fixtures]
  T9 --> T10[10 list tests]
  T9 --> T11[11 detail tests]
  T9 --> T12[12 problem tests]
  T2 --> T12
  T9 --> T13[13 CORS tests]
  T14[14* cache setting] --> T15[15* caching]
  T8 --> T15
  T15 --> T16[16* caching tests]
  T9 --> T16
  T9 --> T17[17* OpenAPI test]
  T8 --> T18[18 end-to-end]
  T2 --> T18
  T18 --> T19[19 docs + ADR]
  T19 --> T20[20 final checks]
```

---

## Tasks

- [x] **1. Add `ReadModelUnavailableError` to the read model port**
  - In `views/port.py`, add `ReadModelUnavailableError(Exception)` with its fixed, generic message (design §4). Not a `DomainError`.
  - Add "Raises `ReadModelUnavailableError` if the data store can't be reached" to the docstrings of all three port methods.
  - Export it from `views/__init__.py`.
  - _Requirements: R4.5, R6.6_
  - _Depends on: none_

- [x] **2. Translate connection failures in `SqlStationReadModel`**
  - In `views/sql.py`, add the `_translate_unavailable()` context manager and `_summary()` helper (design §4). Wrap the body of `list_stations`, `get_station` and `daily_max_readings` in it.
  - Translate `OperationalError` and `InterfaceError` only, chaining the cause. Log one warning with the driver's message on one line.
  - Extend `tests/unit/views/test_sql.py`: a read model over an engine pointed at `closed_local_port()` raises `ReadModelUnavailableError` from each of the three methods; the message is the generic one; `__cause__` is the SQLAlchemy error; `caplog` holds one warning without `SENSITIVE`.
  - _Requirements: R4.5, R9.2_
  - _Depends on: 1_

- [x] **3. Write the station response schemas**
  - In `entrypoints/api/schemas.py`, add `ApiSchema` (extra forbidden, frozen) and `LocationSchema`, `TypicalRangeSchema`, `MeasureSummarySchema`, `StationSummarySchema`, `StationListResponse`, `MeasureSchema`, `StationResponse` (design §5).
  - Every field required, nullable ones as `X | None` with no default. Lists, not tuples. snake_case, no aliases.
  - `from_dto` / `from_domain` / `from_dtos` classmethods naming every field.
  - Example values from seed station T1001 in `json_schema_extra`.
  - _Requirements: R1.2 to R1.5, R2.1 to R2.5, R5.1 to R5.6_
  - _Depends on: none_

- [x] **4. Test the schemas**
  - New `tests/unit/entrypoints/test_schemas.py`: `StationResponse.from_dto(T1001).model_dump(mode="json")` equals a literal dict, field for field; T1002's `typical_range` and T1003's `location` are `None`; a station with no measures gives `[]`; nulls stay present as keys; an extra field or a mutation raises.
  - Use the expectations in `tests.integration.views.seed_data`.
  - _Requirements: R5.2, R5.4, R5.6, R9.3_
  - _Depends on: 3_

- [x] **5. Build the Problem Details module**
  - New `entrypoints/api/problems.py` (design §7): `ProblemDetail` model (extra allowed), `ProblemResponse` (`application/problem+json`, `Cache-Control: no-store`), the `ProblemType` constants and the domain error table with `StationNotFoundError` only.
  - Handlers for `StarletteHTTPException`, `RequestValidationError` (`errors` with `loc`, `msg`, `type` only), `DomainError` (walks the MRO; unmapped is a logged `500`) and `ReadModelUnavailableError` (`503` with `Retry-After: 30`).
  - `install_problem_handlers(app)`, `problem_response_doc(description)` and `COMMON_PROBLEM_RESPONSES` (`500`, `503`) for OpenAPI.
  - _Requirements: R3.1 to R3.4, R4.1 to R4.7, R4.9_
  - _Depends on: 1_

- [x] **6. Add `UnhandledErrorMiddleware`**
  - In `problems.py`, a pure ASGI middleware (design §3): tracks whether the response has started; before it has, logs with `logger.exception` and sends the generic `500` problem; after it has, re-raises.
  - _Requirements: R4.6, R7.1_
  - _Depends on: 5_

- [x] **7. Add the read model dependency and build it in the lifespan**
  - New `entrypoints/api/dependencies.py` with `get_station_read_model` and `StationReadModelDep` (design §6).
  - In `app.py`'s lifespan, build `SqlStationReadModel(session_factory)` and store it as `app.state.station_read_model`. No connection is opened.
  - _Requirements: R6.1 to R6.4_
  - _Depends on: 1_

- [x] **8. Add the stations routes and assemble the app**
  - New `entrypoints/api/routes/stations.py` with `list_stations` and `get_station` as plain `def` routes (design §6), `response_model` set, the `404` documented on the detail route and `COMMON_PROBLEM_RESPONSES` on the router.
  - In `app.py`: call `install_problem_handlers(app)`; add `UnhandledErrorMiddleware` **before** `CORSMiddleware` so it sits inside it; include the stations router with `prefix="/api/v1"`.
  - Check that the existing health tests still pass unchanged.
  - _Requirements: R1.1, R1.7, R2.1, R2.6 to R2.8, R4.8, R6.2, R6.5, R7.1_
  - _Depends on: 3, 6, 7_

- [x] **9. Add the API test fixtures**
  - New `tests/unit/entrypoints/conftest.py`: `fake_read_model` (seed `STATIONS`), `api_app` and `api_client` with `get_station_read_model` overridden, and a `FailingReadModel(error)` stub that raises from every method. A small `CountingReadModel` wrapper (or a call counter on the stub) for R1.7.
  - _Requirements: R6.3, R9.1_
  - _Depends on: 8_

- [x] **10. Test the list endpoint**
  - New `tests/unit/entrypoints/test_stations_list.py`: all five seed stations in reference order inside `{"stations": [...]}`; T1001's entry equals a literal dict; T1003's `location` is `null`; T1006's `measures` is `[]`; an empty fake gives `{"stations": []}`; two requests make two read model calls.
  - _Requirements: R1.1 to R1.7, R9.2, R9.3_
  - _Depends on: 9_

- [x] **11. Test the detail endpoint**
  - New `tests/unit/entrypoints/test_station_detail.py`: T1001 equals a literal dict, every field; T1002's `typical_range` is `null`; missing text is `null`; the reference reaches the read model unchanged (lower case misses, a `%20`-encoded space is decoded once); `/api/v1/stations/NOPE` is a `404` problem with `type` `/problems/station-not-found` and `detail` naming `NOPE`.
  - _Requirements: R2.1 to R2.8, R3.1 to R3.3, R9.2, R9.3_
  - _Depends on: 9_

- [x] **12. Test the problem responses**
  - New `tests/unit/entrypoints/test_problems.py`, covering everything in the design's §10 table row: unknown path `404`, `POST` `405`, `422` through a test-only route with an `int` path parameter (no `input` echoed), `503` with `Retry-After` and no host or password, `RuntimeError` `500` logged with traceback, unmapped `DomainError` `500`, media type, `instance`, `Cache-Control: no-store`, and `/health/ready` unchanged.
  - Real wiring: the shared `client` (closed port, no override) gets a `503` problem from `GET /api/v1/stations`, with no `127.0.0.1` or `SENSITIVE` in the body.
  - _Requirements: R3.3, R4.1 to R4.8, R9.2_
  - _Depends on: 2, 9_

- [x] **13. Test CORS**
  - New `tests/unit/entrypoints/test_cors.py`: the allowed origin gets `Access-Control-Allow-Origin` on a `200`, a `404`, a `503` and a `500`; another origin gets none; a preflight `OPTIONS` for `GET` succeeds.
  - _Requirements: R7.1 to R7.3, R7.5, R9.2_
  - _Depends on: 9_

- [x] **14\*. Add the cache max-age setting**
  - In `config.py`, `cache_max_age_seconds: int = Field(default=300, ge=0)`. Extend `tests/unit/test_config.py`: default, environment override, a negative value rejected.
  - _Requirements: R8.3_
  - _Depends on: none_

- [x] **15\*. Add `ETag` and `Cache-Control`**
  - New `entrypoints/api/caching.py` with `cached_json_response` and the `If-None-Match` parser (design §8).
  - Both routes take `request` and settings and return `cached_json_response(...)`, keeping `response_model`.
  - Add `expose_headers=["ETag"]` to `CORSMiddleware`.
  - _Requirements: R7.4, R8.1 to R8.5_
  - _Depends on: 8, 14_

- [x] **16\*. Test HTTP caching**
  - New `tests/unit/entrypoints/test_caching.py`: `ETag` present and stable across requests; different when the fake's data differs; `304` with no body on a match, on `*` and on a weak match; `200` on a mismatch; `Cache-Control: public, max-age=<setting>`; no `ETag` and `no-store` on a `404`; `ETag` listed in `Access-Control-Expose-Headers` for the allowed origin.
  - _Requirements: R7.4, R8.1 to R8.5, R9.6_
  - _Depends on: 9, 15_

- [x] **17\*. Test the OpenAPI document**
  - New `tests/unit/entrypoints/test_openapi.py`: both paths are listed; the `200` schemas reference `StationListResponse` and `StationResponse`; the detail `404` and both `500` and `503` reference `ProblemDetail` under `application/problem+json`.
  - _Requirements: R4.9, R9.5_
  - _Depends on: 9_

- [x] **18. Add the end-to-end tests**
  - New `tests/integration/api/test_stations_api.py`: `create_app(test_settings)` with no override, through `TestClient`. The list equals `StationListResponse.from_dtos` of the seed summaries as JSON; `T1001` equals `StationResponse.from_dto(T1001)` as JSON; `NOPE` is a `404` problem.
  - Run it in the container against its PostgreSQL 18.
  - _Requirements: R9.4_
  - _Depends on: 2, 8_

- [x] **19. Update the docs and add ADR 0004**
  - README: an "API" section with both endpoints, a `curl` and trimmed response each, a Problem Details example, and the Java path mapping table.
  - `docs/adr/0004-problem-details.md` (design §9) and a row in the ADR index.
  - `docs/PORT_PLAN.md`: feature 4 done; feature 5's brief says the shared pieces exist and it adds `MeasureNotFoundError` to the problem table. Correct anything else this feature found.
  - _Requirements: R10.3 to R10.5_
  - _Depends on: 18 (and 15 if done)_

- [x] **20. Final checks and hand-over**
  - `make check` (lint, format, mypy strict, import-linter, tests with 90% overall and 100% domain coverage) and `make test-integration` pass in the container.
  - No repo content mentions anything outside the project.
  - Copy the files to the repo. Shane runs `make check` and `make test-integration` on the Mac. Then one squashed commit when Shane says so.
  - _Requirements: R10.1, R10.2, R10.6_
  - _Depends on: 1 to 13, 18, 19 (and 14 to 17 if done)_

- [x] **21. Apply the code review fixes** (2026-12-18, second commit)
  - Translate the connection pool's `TimeoutError` to `ReadModelUnavailableError`; one warning per outage, info on recovery.
  - Answer `HEAD` on both routes; `Allow: GET, HEAD`; `HEAD` in CORS; `HEAD` left out of OpenAPI.
  - Percent-encode `instance` and logged paths; keep non-standard statuses; no trailing-slash redirect; document caching in OpenAPI; simplify `_document_problems`.
  - README, design (§13), ADR 0004 and PORT_PLAN updated. Tests in `test_head.py`, `test_problems.py`, `test_openapi.py`, `test_cors.py`, `tests/unit/views/test_sql.py` and the integration read model tests.
  - _Requirements: R4.1, R4.3, R4.5, R4.9, R7.3_
  - _Depends on: 1 to 20_

---

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 List stations | 3, 8, 10 |
| R2 Get one station | 3, 8, 11 |
| R3 Unknown station | 5, 11, 12 |
| R4 Problem Details | 1, 2, 5, 6, 12, 17* |
| R5 Response schemas | 3, 4 |
| R6 Wiring the read model | 1, 7, 8, 9 |
| R7 CORS | 6, 8, 13, 15*, 16* |
| R8 HTTP caching * | 14*, 15*, 16* |
| R9 Testing | 2, 4, 9 to 13, 16*, 17*, 18 |
| R10 Quality gates and docs | 19, 20 |
