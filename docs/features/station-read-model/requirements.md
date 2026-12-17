# Requirements: Station Read Model

**Feature:** `station-read-model`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-17.
**Source:** `docs/PORT_PLAN.md`, Feature 3 and sections 2 and 3, and `docs/OVERVIEW.md` sections 3.2, 4 and 9
**Builds on:** `domain-model` (feature 1) and `database-foundation` (feature 2), both merged
**Java reference:** `river-levels-api/.../station/StationService.java`, `StationRepository.java`, `station_reading/StationReadingService.java`, `StationDailyReadingRepository.java`, `common/ReadOnlyRepository.java`

## Introduction

This feature adds the read side of the API: three queries that read the Java ingestor's tables and return read model DTOs shaped for each query. It is the "light CQRS" part of `docs/OVERVIEW.md`, following the views pattern in *Architecture Patterns with Python*: reads go through plain SQL queries, not through aggregates, repositories or a unit of work, and return their own data shapes rather than domain entities. The DTOs reuse the domain value objects (`Location`, `TypicalRange`, `Measure`, `DailyReading`), so values are still checked by the domain's rules.

Features 4 (`stations-api`) and 5 (`daily-readings-api`) put HTTP endpoints on top of these queries. This feature adds no endpoints.

The Java API answers the same questions, but with several faults that this feature fixes rather than copies:

- The station list runs one extra query per station, and uses an inner join that hides stations with no measures.
- Missing values come back as sentinels: `-1` for the typical range and `0.0` for latitude and longitude.
- A lookup by reference takes whichever row the database returns first, although references are not unique.
- The daily maximum comes from a `max_reading_per_day` view that doesn't exist in the database, and as designed it took one maximum across every measure at a station, mixing level, flow and different datums.

The database is the one described in `db/schema.sql`. It has no unique constraints, nullable timestamps and foreign keys, and sentinels in `NOT NULL` columns. The queries must give correct answers on that data as it is, and `db/seed.sql` already holds a case for each problem.

### In scope

- Read model DTOs: `StationSummary` for the list and `StationDetail` for one station
- `list_stations()`: a `StationSummary` for every station
- `get_station(reference)`: one `StationDetail`, or `StationNotFoundError`
- `daily_max_readings(reference, measure_id, start, end)`: the daily maximum of each measure, computed in SQL
- Mapping database rows to DTOs and domain value objects: sentinels to `None`, defensive handling of rows the domain would reject
- An abstract read model interface, so that features 4 and 5 can test their endpoints against a fake
- Integration tests against the seeded test database, one or more for each caveat in PORT_PLAN section 3

### Out of scope (later features or never)

- HTTP endpoints, response schemas, Problem Details, CORS and caching headers (features 4 and 5)
- Defaulting and validating the date range from query parameters, and the maximum range (feature 5)
- Filters, pagination, rivers, latest reading and level status per station (later OVERVIEW work)
- Raw readings
- Any write to the database, any schema change, indexes and Alembic (PORT_PLAN section 4)
- An ORM mapping, repositories and the unit of work (write side, not needed while Java owns ingestion)
- Caching query results in the process (Java's never-refreshed cache is not copied; HTTP caching is feature 4)

---

## Requirements

### Requirement 1: List stations

**User story:** As the stations API, I want every station with its measures from one call, so that the frontend's map and station picker can be drawn without a request per station.

**Acceptance criteria**

1. The read model SHALL provide `list_stations()`, which returns a `StationSummary` for every station in the database.
2. A `StationSummary` SHALL hold the reference, label, optional `Location`, and for each measure its id, parameter and qualifier. It SHALL hold nothing the list doesn't need, so that the list stays small as stations are added.
3. WHEN a station has no measures THEN it SHALL still be listed, with no measure summaries (a left join, not Java's inner join).
4. The number of database round trips SHALL NOT grow with the number of stations. The design SHALL aim for a single query.
5. WHEN two or more stations share a `station_reference` THEN the list SHALL contain that reference once, as the station with the lowest `id` (Requirement 4).
6. The list SHALL be ordered by station reference, so that the result is stable between calls.
7. WHEN the database holds no stations THEN `list_stations()` SHALL return an empty result, not raise.

### Requirement 2: Get one station

**User story:** As the stations API, I want a station's full detail and measures by its reference, so that the detail page can show the typical range and what is measured there.

**Acceptance criteria**

1. The read model SHALL provide `get_station(reference)`, which returns a `StationDetail` with every field the database holds for the station (reference, label, town, river name, EA area, EA region, optional `Location`, optional `TypicalRange`) and all of its measures as domain `Measure`s (id, parameter, qualifier, datum type, period, unit and value type).
2. IF no station has that reference THEN `get_station` SHALL raise `StationNotFoundError` carrying the reference.
3. The reference SHALL be matched exactly, case and whitespace included, as the EA references are.
4. WHEN two or more stations share the reference THEN `get_station` SHALL return the one with the lowest `id` (Requirement 4).
5. The fields that `StationDetail` shares with `StationSummary` SHALL match the matching entry of `list_stations()`, and the detail's measures SHALL be the same ones, in the same order, as the summary's.

### Requirement 3: Daily maximum readings

**User story:** As the daily readings API, I want the highest value of each measure on each UTC day in a date range, so that the frontend can chart a station's history without mixing level and flow.

**Acceptance criteria**

1. The read model SHALL provide `daily_max_readings(reference, measure_id, start, end)`, which returns `DailyReading`s (day, measure id, maximum value).
2. `start` and `end` SHALL be calendar dates, and the range SHALL be inclusive at both ends. Days SHALL be UTC calendar days, whatever the database session's time zone.
3. The maximum SHALL be computed per measure. WHEN `measure_id` is `None` THEN the result SHALL hold one `DailyReading` for each measure of the station on each day that measure has readings. WHEN `measure_id` is given THEN the result SHALL hold only that measure's readings.
4. The maximum SHALL be computed in SQL from `station_reading` and `station_reading_type`, and SHALL NOT use or create the `max_reading_per_day` view.
5. A reading SHALL count for a station only when both `station_reading.station_id` and its reading type's `station_reading_type.station_id` are that station. WHEN the two disagree THEN the reading SHALL be left out, because it can't be attributed with confidence. (Shane, 2026-12-17: this lets the query use the existing index on `station_reading.station_id`; see Requirement 3.14.)
6. Readings with no timestamp or no reading type SHALL be ignored.
7. Readings that are `NaN` or infinite SHALL be ignored, so that one bad value cannot become a day's maximum.
8. Duplicate readings (same measure, timestamp and value) SHALL NOT change the result.
9. The result SHALL be ordered by day, then by measure id. A day with no readings SHALL be absent, not filled with a placeholder.
10. IF no station has the reference THEN the call SHALL raise `StationNotFoundError`.
11. IF `measure_id` is given and is not one of the station's measures THEN the call SHALL raise `MeasureNotFoundError`.
12. IF `start` is after `end` THEN the call SHALL raise an error before querying. Choosing defaults and limiting the length of the range are left to feature 5.
13. WHEN the station or measure exists but has no readings in the range THEN the call SHALL return an empty result, not raise.
14. The daily query SHALL NOT scan the whole `station_reading` table. It SHALL narrow to one station's readings through the existing index on `station_reading.station_id`. The design SHALL name the index that would make it fast for any range, for Shane to add by hand or in the Alembic work, and this feature SHALL NOT create it.

### Requirement 4: Duplicate station references

**User story:** As a maintainer, I want lookups by reference to behave the same way every time, so that the API stays predictable while the database has no unique constraint on `station_reference`.

**Acceptance criteria**

1. WHEN more than one station row has the same reference THEN every query SHALL use the row with the lowest `id`, and ignore the others and their measures.
2. WHEN a query meets a duplicated reference THEN it SHALL log a warning naming the reference and how many rows share it.
3. Within one station, WHEN two reading types have the same `measure` THEN the station SHALL get that measure once, from the row with the lowest `id`, and a warning SHALL be logged. (A measure id identifies a series, so the same id twice would be ambiguous to clients.)

### Requirement 5: Sentinels and invalid rows

**User story:** As a client of the API, I want a missing value to be shown as missing, so that I never plot a station at 0°N 0°E or colour a river against a range of -1 to -1.

**Acceptance criteria**

1. WHEN either typical range bound is the `-1` sentinel THEN the station's typical range SHALL be `None`.
2. WHEN either latitude or longitude is the `0.0` sentinel THEN the station's location SHALL be `None`. (The Java ingestor stores each one as `0.0` independently when it is missing. A real station exactly on latitude or longitude 0.0 would also lose its location; for UK stations that is accepted.)
3. IF a station's typical range has no sentinel but breaks the domain rule (`low` not below `high`, or not finite) THEN the typical range SHALL be `None` and a warning SHALL be logged with the reference. The station itself SHALL still be returned.
4. IF a location has no sentinel but is out of range or not finite THEN the location SHALL be `None` and a warning SHALL be logged. The station SHALL still be returned.
5. Empty or whitespace-only text in an optional column (town, river name, EA area, EA region, qualifier, datum type, unit, value type) SHALL become `None`. A measure's `period` of zero or less SHALL become `None`.
6. IF a station row has no usable reference or label (null or blank) THEN it SHALL be left out of every result, and a warning SHALL be logged with its `id`. (A station can't be addressed or shown without both.)
7. IF a reading type row has no usable measure id or parameter THEN that measure SHALL be left out, and a warning SHALL be logged with its `id`. The station SHALL still be returned.
8. No query SHALL ever return a DTO or domain object that holds a sentinel, and no bad row SHALL make a whole query fail.

### Requirement 6: Read model interface

**User story:** As a developer of features 4 and 5, I want the read model behind an interface, so that endpoint tests can use a fast in-memory fake instead of PostgreSQL.

**Acceptance criteria**

1. The three queries SHALL be defined on an abstract interface that names only the read model DTOs, domain types and standard library types, with no SQLAlchemy types in its signatures.
2. The DTOs SHALL be immutable, SHALL check their own required fields when built (a non-blank reference and label), and SHALL import nothing from SQLAlchemy, FastAPI or Pydantic, so that the fake and the API layer can use them freely.
3. The PostgreSQL implementation SHALL take the read-only session factory from feature 2, open its own session for each call, and close it afterwards.
4. The system SHALL provide an in-memory fake of the interface, built from DTOs and `DailyReading`s, that follows the same rules for not-found errors, ordering and date ranges, so that features 4 and 5 can use it.
5. `lint-imports` SHALL pass. The domain SHALL stay free of SQLAlchemy and SHALL NOT import the read model, and the entrypoints SHALL reach the database only through the read model.
6. The read model SHALL never write. IF a query tried to write THEN the read-only session SHALL make PostgreSQL reject it.

### Requirement 7: Tests

**User story:** As a maintainer, I want each database quirk proved against real PostgreSQL, so that a later change to the queries can't quietly reintroduce a Java bug.

**Acceptance criteria**

1. Integration tests SHALL run the PostgreSQL read model against the seeded test database from feature 2, and SHALL cover at least every caveat listed in `db/seed.sql`:
   - the complete station T1001, field for field, with both measures
   - T1002's `-1` typical range as `None`, and T1003's `0.0` location as `None`
   - T1004 resolved to station `id` 4, listed once, with a warning logged
   - T1006 listed with no measures
   - measure 101's daily maxima of 0.90 on 1 Dec and 0.40 on 2 Dec, with nothing on 3 Dec
   - the flow reading on 1 Dec not becoming the level maximum
   - reading 1007 (its two station ids disagree) counted for neither T1001 nor T1002
   - readings 1009 (no timestamp) and 1010 (no reading type) ignored
   - an unknown reference raising `StationNotFoundError`, and an unknown measure raising `MeasureNotFoundError`
2. WHEN the test session's time zone is set to something other than UTC THEN a daily maximum test SHALL still give the UTC days above.
3. Cases that the shared seed does not hold (a non-sentinel invalid range, a blank label, a duplicate measure id, a `NaN` reading) SHALL be inserted by the test itself in its rolled-back transaction, not added to `db/seed.sql` unless the design says otherwise.
4. Unit tests SHALL cover the row-to-DTO mapping (sentinels and invalid values) and the DTOs' own checks without a database.
5. The fake read model SHALL have tests showing that it agrees with the PostgreSQL read model on the seeded cases (optional *).
6. A test SHALL show that `list_stations()` uses a fixed number of queries, whatever the number of stations (optional *).

### Requirement 8: Quality gates and documentation

**User story:** As a maintainer, I want this feature to meet the same bar as the rest of the code, so that the project stays consistent.

**Acceptance criteria**

1. All new code SHALL pass `mypy --strict`, Ruff and `lint-imports` with the existing configuration and no new blanket ignores.
2. `make check` SHALL still pass without a database, with overall coverage at or above 90% and the domain at 100%. `make test-integration` SHALL pass against PostgreSQL 18.
3. Any change to the import-linter contracts SHALL be explained in the design.
4. `docs/PORT_PLAN.md` SHALL be corrected if this feature finds anything that differs from it.
5. Changes to the `Makefile`, `.github/workflows/ci.yml` and `.pre-commit-config.yaml`, if any, SHALL be supplied as files for Shane to copy.

---

## Decisions (Shane, 2026-12-17)

1. **Read model DTOs (Shane, 2026-12-17).** `list_stations()` returns `StationSummary` and `get_station()` returns `StationDetail`, both built from domain value objects. The daily query returns domain `DailyReading`s, which are already a read result. The domain `Station` entity is not used by the read side; the later latest reading, level status and river counts fit as DTO fields, not entity fields. Feature 4 maps each DTO onto its Pydantic schema.
2. **Dates, inclusive, in UTC.** The daily query takes `date`s, not instants. Feature 5 turns query parameters into dates.
3. **Either sentinel means missing.** One `-1` bound drops the whole typical range, and one `0.0` coordinate drops the whole location (Requirement 5).
4. **Skip, don't fail.** Rows the domain would reject are logged and skipped, or the bad field becomes `None`, so one bad row never breaks the list (Requirement 5).
5. **Duplicate references: lowest id only.** The other stations with that reference, and their measures, are hidden rather than merged.
6. **Readings need both station ids to agree.** A reading whose `station_id` disagrees with its reading type's station is left out, so the daily query can use the existing `station_id` index (Requirement 3.5, 3.14). A `(station_id, time_stamp)` index is the later fix for speed over long ranges.
