# Requirements: Daily Readings API

**Feature:** `daily-readings-api`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-18.
**Source:** `docs/PORT_PLAN.md`, Feature 5, and `docs/OVERVIEW.md`
**Builds on:** `station-read-model` (feature 3) and `stations-api` (feature 4), both merged
**Java reference:** `river-levels-api/.../station_reading/StationReadingController.java`, `StationReadingService.java`, `StationDailyReading.java`, `StationDailyReadingRecord.java`, `StationDailyReadingCompositeKey.java`, and their tests

## Introduction

This feature adds the endpoint the React frontend uses to draw a station's chart: the highest value of each measure on each day over a date range.

- `GET /api/v1/stations/{reference}/readings/daily?start&end&measure`

The endpoint reads through `StationReadModel.daily_max_readings`, which feature 3 built and which already computes the maximum **per measure** in SQL. It reuses everything feature 4 set up: the read model dependency, Problem Details from one place, `503` when the database is down, CORS, `HEAD`, and `ETag` caching. The new work is the query parameters (parsing, defaults and limits), the response shape, and one new problem type for an unknown measure.

The Java endpoint (`GET /station/{reference}/dailyreadings?start&end`) answers the same question, with faults that this feature fixes rather than copies:

- It reads the `max_reading_per_day` view, which lived in the database but was created by hand: no code in the Java repository defines it, and it isn't in the schema dump in `db/schema.sql`. The Python API doesn't depend on the view. It computes the daily maxima itself in the read model's SQL (`DAILY_MAX_SQL` in `views/sql.py`).
- As designed, that view took one maximum across every measure of a station, so a river level in metres and a flow in cubic metres per second could be mixed into one number.
- Unparseable dates are silently ignored and the defaults used instead.
- It allows ranges of up to 5 years but its error message says 365 days.
- An unknown station gives a `500`, not a `404`.

### In scope

- `GET /api/v1/stations/{reference}/readings/daily`, with optional `start`, `end` and `measure` query parameters
- Defaulting the range the way Java does: no dates gives the last 365 days, one date gives a 365-day range from or to it
- `422` Problem Details for a bad date, `start` after `end`, a range over the limit, or a blank `measure`
- A maximum range, configurable in settings, with an error message that states the real limit
- `404` Problem Details for an unknown station, and for a measure the station doesn't have, each with its own `type`
- A response that groups the daily maxima by measure, so level and flow never mix
- `ETag`, `Cache-Control` and `304` like the station endpoints, and `HEAD` (optional *, as in feature 4)
- OpenAPI documentation, unit tests for the date rules, API tests against the fake read model, and one end-to-end test against the seeded database

### Out of scope (later features or never)

- Raw (15-minute) readings, the latest reading, and level status (later OVERVIEW work)
- Aggregates other than the daily maximum (minimum, mean): a follow-up feature (Shane, 2026-12-18). It would add an optional `statistic` query parameter defaulting to `max`, so this endpoint's requests and responses stay valid
- Periods other than a UTC day
- Days in a time zone other than UTC
- Pagination of the readings: the range limit bounds the response size instead
- Any change to the read model's SQL, the database, or the `(station_id, time_stamp)` index (already a README step)
- Keeping Java's path (`/station/{reference}/dailyreadings`): `/api/v1` only, as decided for feature 4
- Changing the React frontend itself (separate repository)

---

## Requirements

### Requirement 1: Daily maxima for a station

**User story:** As the React frontend, I want the highest value of each of a station's measures on each day of a range, so that I can chart how the river has behaved.

**Acceptance criteria**

1. WHEN a client sends `GET /api/v1/stations/{reference}/readings/daily` for a station that exists THEN the API SHALL respond `200` with the daily maxima that `StationReadModel.daily_max_readings` returns for that station and range.
2. Each daily maximum SHALL hold its `date` (a UTC calendar day, `YYYY-MM-DD`) and its `max_value` (a JSON number, ADR 0001).
3. The response SHALL echo the `start` and `end` dates actually used, after defaulting (Requirement 2), so that the client knows the range it got.
4. WHEN a day has no readings THEN that day SHALL be absent. The API SHALL NOT invent a value or send a sentinel for it.
5. The `reference` SHALL be matched exactly as given, including case, and percent-decoded once, as in feature 4 (Requirement 2.7 and 2.8 there).

### Requirement 2: Date range defaults

**User story:** As the React frontend, I want sensible defaults when I leave out one or both dates, so that a plain request shows the last year without the client working out dates.

**Acceptance criteria**

1. `start` and `end` SHALL be inclusive UTC calendar days. A range from `start` to `end` holds `end - start + 1` days.
2. "Today" SHALL be the current UTC date when the request is handled.
3. WHEN neither `start` nor `end` is given THEN the range SHALL be the 365 days ending today (`end` = today, `start` = today minus 364 days).
4. WHEN only `start` is given THEN `end` SHALL be `start` plus 364 days, so the range is 365 days.
5. WHEN only `end` is given THEN `start` SHALL be `end` minus 364 days, so the range is 365 days.
6. WHEN both are given THEN both SHALL be used as given.
7. The default length SHALL be a named constant, so that it reads as a decision and not a magic number (Decision 3).
8. A range that reaches past today SHALL be allowed; the days with no data are simply absent (1.4).

### Requirement 3: Date validation

**User story:** As a client developer, I want a clear `422` when I send a bad date, so that I find my mistake rather than getting data for a range I didn't ask for (Java ignores bad dates).

**Acceptance criteria**

1. `start` and `end` SHALL be accepted only as `YYYY-MM-DD` dates (Decision 1).
2. IF `start` or `end` is not a valid `YYYY-MM-DD` date (for example `2026-13-01`, `yesterday`, a timestamp with a time of day, or a Unix number) THEN the API SHALL respond `422` Problem Details, with an entry in `errors` whose `loc` names the parameter.
3. IF `start` is after `end` (given or defaulted) THEN the API SHALL respond `422` Problem Details naming both parameters.
4. IF defaulting would take a date outside the range Python's `date` can hold (before year 1 or after year 9999) THEN the API SHALL respond `422` Problem Details, never `500`.
5. Error messages SHALL NOT include the rejected value, so that client input is never echoed back (PORT_PLAN, Feature 5).
6. All validation SHALL happen before the read model is called, so that the read model's own `ValueError` checks never fire for client input and a bad request costs no query.

### Requirement 4: Maximum range

**User story:** As the operator, I want a limit on how many days one request can cover, so that one request can't make the database scan years of 15-minute readings, and clients learn the real limit from the error (Java's message is wrong).

**Acceptance criteria**

1. The maximum number of days in a range SHALL come from a setting, `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS`, which SHALL be a positive whole number of at least 365 (the default range must always fit).
2. The default SHALL be 1,827 days, Java's real limit of 5 years (Decision 2).
3. IF a range (given or defaulted) holds more days than the limit THEN the API SHALL respond `422` Problem Details whose message states the limit in days.
4. The limit SHALL be checked before the read model is called.
5. A range of exactly the limit SHALL be allowed.

### Requirement 5: Choosing a measure

**User story:** As the React frontend, I want to ask for one measure only, so that the level chart doesn't download the flow series too.

**Acceptance criteria**

1. WHEN the `measure` query parameter is absent THEN the response SHALL cover every measure of the station.
2. WHEN `measure` is given THEN it SHALL be a measure id exactly as the station endpoints return it (`measures[].id`), and the response SHALL cover that measure only.
3. IF `measure` is given but empty or only whitespace THEN the API SHALL respond `422` Problem Details.
4. IF the station has no measure with that id THEN the API SHALL respond `404` Problem Details with its own `type` (for example `/problems/measure-not-found`), naming the station and the measure in `detail`.
5. `MeasureNotFoundError` SHALL be mapped in the one place that maps domain errors (`DOMAIN_PROBLEMS`), not in the route.

### Requirement 6: Response grouped by measure

**User story:** As the React frontend, I want the values grouped by measure, with what each measure is, so that I draw one line per measure and never put metres and cubic metres per second on one axis.

**Acceptance criteria**

1. The response SHALL be a JSON object holding the station `reference`, the `start` and `end` used, and a `measures` array (Decision 4).
2. Each entry in `measures` SHALL hold the measure's `id`, `parameter`, `qualifier` and `unit` (from the station's measures, `null` where missing), and a `readings` array of `{date, max_value}`.
3. `measures` SHALL hold every measure covered (Requirement 5), in the station's measure order, including a measure with no readings in the range, whose `readings` SHALL be an empty array (Decision 5).
4. Each `readings` array SHALL be ordered by `date`, oldest first, with at most one entry per date.
5. A station with no measures SHALL give `200` with an empty `measures` array.
6. Field names SHALL be snake_case, every field SHALL always be present with `null` for a missing value, and the schemas SHALL reject extra fields and be immutable, as in feature 4.
7. Each schema SHALL be built from the read model results by an explicit mapping that names every field.

### Requirement 7: Errors

**User story:** As a client developer, I want this endpoint's errors in the same format as the station endpoints, so that the frontend handles them in one place.

**Acceptance criteria**

1. Every error SHALL be RFC 9457 Problem Details through feature 4's handlers, with `Cache-Control: no-store`.
2. WHEN the station doesn't exist THEN the API SHALL respond `404` with the existing `/problems/station-not-found` type.
3. WHEN the database can't be reached THEN the API SHALL respond `503` with `Retry-After`, and no connection details, as in feature 4.
4. WHEN any other unexpected exception occurs THEN the API SHALL respond `500` with a generic `detail` and log it.
5. The route SHALL NOT catch exceptions itself.
6. The OpenAPI document SHALL list the `404` and `422` responses for this endpoint with the Problem Details schema.

### Requirement 8: HTTP behaviour

**User story:** As the React frontend, I want this endpoint to behave like the station endpoints, so that my fetch code and the browser's cache treat them alike.

**Acceptance criteria**

1. The endpoint SHALL answer `GET` and `HEAD`, with `HEAD` giving the same status and headers without a body.
2. CORS SHALL work for it as for the station endpoints, on success and on errors.
3. The endpoint SHALL send an `ETag` computed from the body and `Cache-Control: public, max-age=<RIVER_LEVELS_CACHE_MAX_AGE_SECONDS>`, and SHALL answer `304` to a matching `If-None-Match` (optional *).
4. The route SHALL be a plain `def` function, reading through the `StationReadModel` port from `StationReadModelDep`, and SHALL NOT import SQLAlchemy or psycopg.

### Requirement 9: Testing

**User story:** As a maintainer, I want the date rules pinned by fast tests and the endpoint proven once against the real database, so that the edge cases can't regress.

**Acceptance criteria**

1. Unit tests SHALL cover the date defaulting and validation without HTTP, as parametrised tests: each combination of given and missing dates, `start` after `end`, a range of exactly the limit and one day over, and defaults that would leave the `date` range. "Today" SHALL be supplied to the code under test, so that no test depends on the real clock.
2. API tests SHALL use `FakeStationReadModel` through the dependency override and SHALL cover at least: all measures, one measure, an unknown station, an unknown measure, a blank measure, a station with no measures, a measure with no readings in the range, each kind of bad date, the range limit, a database failure (`503`), and `HEAD`.
3. A test SHALL check the exact JSON of one full response, field for field.
4. One end-to-end test SHALL run against the seeded PostgreSQL database through the real lifespan wiring, marked `integration`, using `DAILY_MAXIMA` and the other expectations in `tests/integration/views/seed_data.py`.
5. Tests SHALL check that a `422` never contains the rejected value.
6. When Requirement 8.3 is built, tests SHALL cover the `ETag`, a `304` on a match and no `ETag` on errors (optional *).

### Requirement 10: Quality gates and documentation

**User story:** As a maintainer, I want this feature to meet the same bar as the rest of the code, so that the project stays consistent.

**Acceptance criteria**

1. All new code SHALL pass `mypy --strict`, Ruff and `lint-imports` with the existing configuration and no new blanket ignores.
2. `make check` SHALL still pass without a database, with overall coverage at or above 90% and the domain at 100%. `make test-integration` SHALL pass against PostgreSQL 18.
3. The README SHALL list the endpoint with an example `curl` and response, the defaults, the limit and its setting, and say that it replaces Java's `/station/{reference}/dailyreadings`.
4. `.env.example` SHALL list `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS`.
5. `docs/PORT_PLAN.md` SHALL mark feature 5 done and be corrected if this feature finds anything that differs from it.
6. Changes to the `Makefile`, `.github/workflows/ci.yml` and `.pre-commit-config.yaml`, if any, SHALL be supplied as files for Shane to copy.

---

## Draft decisions (for Shane to confirm)

1. **Dates, not instants.** `start` and `end` are `YYYY-MM-DD` UTC days. Java took ISO instants (`2026-12-01T00:00:00Z`), but the values are per UTC day and the read model takes dates, so a time of day would be meaningless or silently dropped. PORT_PLAN's "timezone-naive" check then has nothing to check: a date with a time is simply a `422`. The alternative is accepting instants and taking their UTC date, which keeps the frontend's current calls closer to Java's.
2. **Limit of 1,827 days (5 years) by default.** That is Java's real limit, with the message fixed. A tighter default such as 366 days keeps responses smaller (5 years of one station's 3 measures is about 5,500 values, roughly 150 KB of JSON before compression).
3. **"365 days" means 365 days inclusive.** Java subtracts 365 days from now, which with inclusive dates would be 366 days. This keeps "last 365 days" literally true. The alternative is copying Java's arithmetic (`today - 365`).
4. **Grouped, self-describing response.** `{"reference", "start", "end", "measures": [{"id", "parameter", "qualifier", "unit", "readings": [{"date", "max_value"}]}]}`. Carrying `parameter` and `unit` means the frontend can label each line without calling the station endpoint first. It costs a station lookup alongside the daily query (the design decides how).
5. **Empty measures are listed.** A measure with no readings in the range appears with `"readings": []`, so the client can tell "no data" from "no such measure". The alternative is leaving it out.
6. **`404` for an unknown measure**, as PORT_PLAN says, with its own type `/problems/measure-not-found`. The alternative is `422`, treating it as a bad query parameter; `404` matches the read model's `MeasureNotFoundError` and the station case.
