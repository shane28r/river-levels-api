# ADR 0003: Read model: views return DTOs

**Status:** Accepted (2026-12-17)

## Context

The API's first queries list stations, show one station and chart its daily maxima. The data is the Java ingestor's (ADR 0002): no unique station reference, sentinels (`-1`, `0.0`) in `NOT NULL` columns, nullable timestamps and foreign keys, and a reading table whose only index is on `station_reading.station_id`, which grows by roughly 175 million rows a year.

`docs/OVERVIEW.md` plans a light CQRS split: aggregates, repositories and a unit of work for writes, and plain queries for reads. This service writes nothing yet, so the read side comes first and has to stand on its own.

## Decision

- **Views return DTOs, not domain entities.** `list_stations()` returns `StationSummary`s and `get_station()` a `StationDetail`. They are frozen dataclasses built from the domain value objects (`Location`, `TypicalRange`, `Measure`), so values still pass the domain's rules. The daily query returns domain `DailyReading`s, which are already a read result. The domain `Station` entity is for the write side; later read fields such as the latest reading and level status become DTO fields.
- **`views` is its own layer**, beside `adapters` and `service_layer` and independent of both, under `entrypoints` and over `domain`. import-linter enforces it, and keeps the DTOs, the `StationReadModel` port and the row mapping free of SQLAlchemy, FastAPI and Pydantic. Only `SqlStationReadModel` uses SQLAlchemy, through Core `text()` statements with bound parameters and no ORM mapping.
- **SQL does the set work, Python does the judgement.** Joins, filters and the daily `max()` run in PostgreSQL. Which duplicate wins, what a sentinel means and what to log happen in a pure mapping function with its own unit tests.
- **Bad rows are skipped and logged, never fatal.** A bad field becomes `None`, a station with no usable reference or label is left out, and each case logs a warning. Either sentinel bound drops the typical range, and either sentinel coordinate drops the location. A duplicated reference resolves to the lowest `id`.
- **Order is code point order.** Lists are sorted in Python, and the daily query orders measure ids with `COLLATE "C"`, so results don't depend on the database's collation and the fake can match them exactly.
- **A reading counts only when both station ids agree.** The daily query filters on `station_reading.station_id` and on its reading type's `station_id`. The first lets PostgreSQL use the existing index, so a request reads one station's rows rather than the whole table. A reading whose two ids disagree can't be attributed with confidence, so it is left out.

## Consequences

- Endpoints can be tested against `tests.fakes.FakeStationReadModel`, with no database, and integration tests prove each schema quirk against real PostgreSQL.
- The same bad rows log warnings on every call until the data is fixed. Acceptable at current traffic; rate-limit later if it gets noisy.
- A real coordinate of exactly `0.0`, or a typical range bound of exactly `-1.0`, reads as missing. Fixed properly when the columns become nullable under Alembic.
- The daily query's cost grows with a station's whole history until a `(station_id, time_stamp)` index exists. The README gives the non-blocking command to add it by hand, and the Alembic work picks it up. Revisit with a precomputed daily table only if the numbers after the index call for it.
- Readings whose station ids disagree are invisible. The Java ingestor sets both from one lookup, so none are expected; a data-quality check can count them later.
