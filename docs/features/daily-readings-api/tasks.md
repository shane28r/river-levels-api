# Implementation Plan: Daily Readings API

**Feature:** `daily-readings-api`
**Stage:** 3 of 3 (Implementation Planning). Approved 2026-12-18.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-18

Tasks marked with `*` are optional. Each task says which requirements it covers (`R3.5` means Requirement 3, criterion 5) and which tasks must come first. Work happens on `feature/daily-readings-api`, branched from `main` at `03a877a` (features 1 to 4 merged). Nothing is committed or pushed until Shane says so. Shane prefers one squashed commit per feature.

Checks run in the cloud container and the files are copied to the repo, as for earlier features. The end-to-end test needs the container's own PostgreSQL 18 (from conda-forge through micromamba, as in project memory); Shane then runs `make test-integration` once on the Mac. No `Makefile`, `ci.yml` or pre-commit changes are expected.

```mermaid
graph LR
  T1[1 setting] --> T4[4 query dependency]
  T2[2 date_range] --> T3[3 date_range tests]
  T2 --> T4
  T5[5 schemas] --> T6[6* schema tests]
  T4 --> T5
  T7[7 measure-not-found] --> T8[8 route]
  T4 --> T8
  T5 --> T8
  T8 --> T9[9 API fixtures]
  T9 --> T10[10 success tests]
  T9 --> T11[11 error tests]
  T9 --> T12[12* caching tests]
  T9 --> T13[13* OpenAPI test]
  T8 --> T14[14 end-to-end]
  T14 --> T15[15 docs + ADR]
  T15 --> T16[16 final checks]
```

---

## Tasks

- [x] **1. Add the `daily_readings_max_days` setting**
  - In `config.py`, add `daily_readings_max_days: int = Field(default=1827, ge=365)` with a comment saying why 365 is the floor (the default range must fit).
  - Extend `tests/unit/test_config.py`: default 1827; 365 accepted; 364 and 0 rejected; read from `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS`.
  - _Requirements: R4.1, R4.2_
  - _Depends on: none_

- [x] **2. Write the date rules in `date_range.py`**
  - New `entrypoints/api/date_range.py` with no FastAPI, Pydantic or settings imports (design §4).
  - `DEFAULT_RANGE_DAYS = 365`, `LATEST_END = date.max - timedelta(days=1)`, `DateRange` (frozen, with `days`), `DateRangeError(ValueError)` carrying `error_type` and `parameter`.
  - `resolve_date_range(start, end, *, today, max_days)` applying steps 1 to 7 in order, catching `OverflowError` for steps 2 and 3. Write 364 as `DEFAULT_RANGE_DAYS - 1`.
  - Messages are fixed text or name the limit; none contains an input date.
  - _Requirements: R2.1, R2.3 to R2.8, R3.3, R3.4, R3.5, R4.3, R4.5_
  - _Depends on: none_

- [x] **3. Test the date rules**
  - New `tests/unit/entrypoints/test_date_range.py`, parametrised (design §9): the four given/missing combinations; a leap year; a range past today; exactly `max_days` and one over; start after end; overflow at `date.min` and `date.max`; `end` of `9999-12-30` and `9999-12-31`; `DateRange.days`.
  - For each error: its `error_type`, its `parameter`, and that the message holds no ISO date from the input.
  - Assert `DEFAULT_RANGE_DAYS` equals the setting's floor of 365, so the two can't drift apart.
  - _Requirements: R9.1_
  - _Depends on: 1, 2_

- [x] **4. Parse the query parameters**
  - In `dependencies.py`, add `get_today()` (current UTC date) and `TodayDep`.
  - New `entrypoints/api/readings_query.py` (design §5): `IsoDate` (text check with `[0-9]`, then Pydantic's `date`), `MeasureId` (rejects blank, returns the value unchanged), `DailyReadingsQuery`, `daily_readings_query` and `DailyReadingsQueryDep`.
  - `measure` gets `Query(max_length=255)`. Each parameter gets a `description` that states the format, the default and the limit.
  - Turn a `DateRangeError` into `RequestValidationError` with `loc` `["query", parameter]` or `["query"]`.
  - _Requirements: R2.2, R3.1, R3.2, R3.5, R3.6, R4.4, R5.1 to R5.3_
  - _Depends on: 1, 2_

- [x] **5. Write the response schemas**
  - In `schemas.py`, add `DailyMaxValue`, `MeasureDailyReadings` and `DailyReadingsResponse` on `ApiSchema` (design §6). Import the `datetime` module so the `date` field doesn't clash with its type.
  - `DailyReadingsResponse.from_results(station, query, readings)`: walk `station.measures` in order, keep only `query.measure_id` when set, give each its readings by date or an empty list, and ignore readings for measures the station didn't list. Name every field.
  - OpenAPI example from the seed station's real ids and `DAILY_MAXIMA`.
  - _Requirements: R1.2 to R1.4, R6.1 to R6.7_
  - _Depends on: 4 (for `DailyReadingsQuery`)_

- [x] **6\*. Test the schemas**
  - Extend `tests/unit/entrypoints/test_schemas.py`: grouping and order; one measure kept; a measure with no readings; a station with no measures; a reading for an unlisted measure dropped; extra fields rejected; frozen.
  - _Requirements: R6.3 to R6.6_
  - _Depends on: 5_

- [x] **7. Map `MeasureNotFoundError` to a problem**
  - In `problems.py`, add `MEASURE_NOT_FOUND = ProblemType("/problems/measure-not-found", "Measure not found", 404)` and its `DOMAIN_PROBLEMS` row.
  - Extend `tests/unit/entrypoints/test_problems.py` for the new row.
  - _Requirements: R5.4, R5.5, R7.1_
  - _Depends on: none_

- [x] **8. Add the route**
  - In `routes/stations.py`, add `get_daily_readings` at `/{reference}/readings/daily`, `methods=READ_METHODS`, `response_model=DailyReadingsResponse`, `responses` with `CACHED_RESPONSES` and the `404` (design §7).
  - Body: `get_station`, then `daily_max_readings`, then `from_results`, then `cached_json_response`. No `try`/`except`. A plain `def`.
  - Docstring states the UTC days, the defaults and the limit.
  - _Requirements: R1.1, R1.5, R5.1, R5.2, R7.2 to R7.5, R8.1, R8.2, R8.4_
  - _Depends on: 4, 5, 7_

- [x] **9. Extend the API test fixtures**
  - In `tests/unit/entrypoints/conftest.py`: `CountingReadModel` counts `daily_max_readings` calls; the fake gets the seed `DAILY_MAXIMA`; a fixture overrides `get_today` with a fixed date.
  - _Requirements: R9.1, R9.2_
  - _Depends on: 8_

- [x] **10. Test successful requests**
  - New `tests/unit/entrypoints/test_daily_readings.py`: all measures; one measure; a measure with no readings; a station with no measures; each default (none, only `start`, only `end`) against the fixed today, with `start` and `end` echoed; a percent-encoded reference; `HEAD` gives the same status and headers with no body; CORS on success.
  - One test pins a whole response field for field.
  - _Requirements: R1, R2, R5.1, R5.2, R6, R8.1, R8.2, R9.2, R9.3_
  - _Depends on: 9_

- [x] **11. Test errors**
  - In the same file: unknown station `404`; unknown measure `404` with the new `type`; blank and overlong `measure` `422`; each bad date form (`2026-1-01`, `2026-13-01`, `2026-02-30`, `2026-12-01T00:00:00`, `1733011200`, `yesterday`, full-width digits) `422` with the right `loc`; start after end; over the limit, with the limit in the message; `end=9999-12-31`; `503` with `Retry-After`; CORS on an error.
  - For every `422`: the body doesn't contain the rejected text, and the read model was not called.
  - _Requirements: R3, R4.3, R4.4, R5.3, R5.4, R7.1 to R7.3, R9.2, R9.5_
  - _Depends on: 9_

- [x] **12\*. Test caching**
  - `ETag` and `Cache-Control` on a `200`; `304` on a matching `If-None-Match`; no `ETag` and `Cache-Control: no-store` on a `404` and a `422`.
  - _Requirements: R8.3, R9.6_
  - _Depends on: 9_

- [x] **13\*. Test the OpenAPI document**
  - Extend `test_openapi.py`: the path is listed under `GET` only, with `200`, `304`, `404`, `422` (Problem Details) and its three query parameters.
  - _Requirements: R7.6_
  - _Depends on: 9_

- [x] **14. Add the end-to-end test**
  - New `tests/integration/api/test_daily_readings_api.py`, marked `integration`, through the real lifespan against the seeded database, with explicit dates: the seed station's response matches `DAILY_MAXIMA` grouped by measure; one measure; unknown measure `404`.
  - _Requirements: R9.4_
  - _Depends on: 8_

- [x] **15. Update the docs**
  - `README.md`: the endpoint, an example `curl` and response, the defaults, the limit and its setting, and that it replaces Java's `/station/{reference}/dailyreadings`.
  - `.env.example`: `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS`.
  - `docs/PORT_PLAN.md`: mark feature 5 done; replace the "`max_reading_per_day` doesn't exist" wording with: the view was made by hand in the database, no Java code defines it, it isn't in `db/schema.sql`, and the Python API doesn't use it.
  - New `docs/adr/0005-daily-readings-dates.md` (design §10), listed in `docs/adr/README.md`.
  - No repo content mentions anything outside the project.
  - _Requirements: R10.3 to R10.5_
  - _Depends on: 14_

- [x] **16. Final checks**
  - `make check` (lint, format, mypy strict, import-linter, tests with 90% overall and 100% domain coverage) and `make test-integration` pass in the container.
  - Copy the files to the repo and tick this list. Shane runs `make check` and `make test-integration` on the Mac. Then one squashed commit when Shane says so.
  - _Requirements: R10.1, R10.2, R10.6_
  - _Depends on: 1 to 11, 14, 15 (and 6, 12, 13 if done)_

- [x] **17. Apply the code review fixes**
  - Reject repeated and unknown query parameters; NUL in a reference is a `404`; `from_results` takes dates, not the query; a defaulted `end` past `9999-12-30` blames `start`; the default limit text comes from `Settings`; `get_now` and a `max-age` cut short at midnight UTC for the default range; literal JSON in the end-to-end tests; README wording. See design §13.
  - _Requirements: R3, R7, R8.3, R9.4, R10.3_
  - _Depends on: 16_

---

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 Daily maxima | 5, 8, 10 |
| R2 Defaults | 2, 3, 4, 10 |
| R3 Date validation | 2, 3, 4, 11 |
| R4 Maximum range | 1, 2, 3, 4, 11 |
| R5 Choosing a measure | 4, 7, 8, 10, 11 |
| R6 Grouped response | 5, 6*, 10 |
| R7 Errors | 7, 8, 11, 13* |
| R8 HTTP behaviour | 8, 10, 12* |
| R9 Testing | 3, 9, 10, 11, 12*, 14 |
| R10 Quality gates and docs | 15, 16 |
