# Implementation Plan: Station Read Model

**Feature:** `station-read-model`
**Stage:** 3 of 3 (Implementation Planning). Approved 2026-12-17.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-17

Tasks marked with `*` are optional. Each task says which requirements it covers (`R3.5` means Requirement 3, criterion 5) and which tasks must come first. Work happens on `feature/station-read-model`, branched from `main` at `1d8522b` (features 1 and 2 merged). Nothing is committed or pushed until Shane says so. Shane prefers one squashed commit per feature.

Checks run in the cloud container and the files are copied to the repo, as for earlier features. For the integration tests the container needs its own PostgreSQL 18 (from conda-forge through micromamba, as in project memory). Shane then runs `make test-integration` once on the Mac against the Docker database. No `Makefile`, `ci.yml` or pre-commit changes are expected. If task 19 needs one, the file is attached for Shane to copy.

```mermaid
graph LR
  T1[1 require_text] --> T3[3 DTOs]
  T2[2 package + contracts] --> T3
  T3 --> T4[4 DTO tests]
  T3 --> T5[5 port]
  T3 --> T6[6 mapping]
  T6 --> T7[7 mapping tests]
  T5 --> T8[8 SQL stations]
  T6 --> T8
  T8 --> T9[9 SQL daily]
  T9 --> T10[10 SQL unit test]
  T5 --> T11[11 fake + tests]
  T8 --> T12[12 int. stations]
  T9 --> T13[13 int. daily]
  T17[17 seed comments] --> T13
  T9 --> T14[14* index plan]
  T8 --> T15[15* one query]
  T11 --> T16[16* agreement]
  T12 --> T16
  T13 --> T16
  T13 --> T18[18 docs + ADR]
  T18 --> T19[19 final checks]
```

---

## Tasks

- [x] **1. Make the domain's blank-text check public**
  - In `domain/model.py`, rename `_require_text` to `require_text` and update its callers, including `_require_optional_text`. The behaviour doesn't change.
  - `make check` passes and domain coverage stays at 100%.
  - _Requirements: R6.2 (design §3.1)_
  - _Depends on: none_

- [x] **2. Create the `views` package and the import-linter contracts**
  - New `src/river_levels/views/__init__.py` with a module docstring. The re-exports are added as the modules land.
  - In `pyproject.toml`: add `river_levels.views` to the middle layer, add the "Read model DTOs, port and mapping are framework-free" contract, and rename the entrypoints contract to "...through adapters or views" (design §2).
  - `make arch` passes.
  - _Requirements: R6.5, R8.3_
  - _Depends on: none_

- [x] **3. Add the DTOs**
  - `views/dtos.py`: `MeasureSummary` (with `from_measure`), `StationSummary` and `StationDetail` (with `summary()`), frozen, slotted and keyword-only, as in design §3.1.
  - `__post_init__` uses `require_text` for reference and label, coerces `measures` to a tuple, and rejects duplicate measure ids with `InvalidDomainValueError`.
  - _Requirements: R1.2, R2.1, R2.5, R6.2_
  - _Depends on: 1, 2_

- [x] **4. Unit tests for the DTOs**
  - `tests/unit/views/test_dtos.py`: blank and whitespace-only reference and label rejected; a list of measures stored as a tuple; duplicate measure ids rejected; `summary()` keeps reference, label, location and measure order; `MeasureSummary.from_measure` copies id, parameter and qualifier; equality is field-wise.
  - _Requirements: R6.2, R7.4_
  - _Depends on: 3_

- [x] **5. Add the port**
  - `views/port.py`: `StationReadModel` ABC with `list_stations`, `get_station` and `daily_max_readings`. The docstrings state the ordering, the inclusive UTC dates and the errors (design §3.3).
  - _Requirements: R3.1, R3.2, R6.1_
  - _Depends on: 3_

- [x] **6. Add the row-to-DTO mapping**
  - `views/mapping.py`: `MeasureRow`, `StationRow` and `stations_from_rows(rows) -> list[StationDetail]`, applying every rule in the design §4 table in that order. The validity check runs before the duplicate check.
  - Sentinels: either typical range bound `-1.0` gives `None`, and either coordinate `0.0` gives `None`. An invalid range or location gives `None` and a warning.
  - Blank optional text and a period `<= 0` become `None`. Measures are sorted by measure id.
  - Warnings go to the `river_levels.views` logger, with ids, references and measure ids only.
  - The safety net: any other `InvalidDomainValueError` skips that station with a warning.
  - _Requirements: R1.5, R2.4, R4.1 to R4.3, R5.1 to R5.8_
  - _Depends on: 3_

- [x] **7. Unit tests for the mapping**
  - `tests/unit/views/test_mapping.py`, with a `StationRow` builder that has good defaults. Cover every case listed in design §8.1, and check warnings with `caplog` by logger name and level.
  - `mapping.py` reaches 100% line and branch coverage from unit tests alone.
  - _Requirements: R7.4, and R4 and R5 by test_
  - _Depends on: 6_

- [x] **8. Add `SqlStationReadModel`: list and get**
  - `views/sql.py`: the station statement from design §5.1 as two constant `text()` strings (with and without `WHERE s.station_reference = :reference`), schema-qualified. Rows are turned into `StationRow`s and passed to `stations_from_rows`.
  - `list_stations()` returns summaries sorted in Python by reference. `get_station()` returns the single detail, or raises `StationNotFoundError`.
  - Each call opens and closes its own session from the injected `sessionmaker`, and never commits.
  - Re-export the DTOs, the port and `SqlStationReadModel` from `views/__init__.py`.
  - _Requirements: R1.1 to R1.7, R2.1 to R2.5, R6.3, R6.6_
  - _Depends on: 5, 6_

- [x] **9. Add `SqlStationReadModel`: daily maximum**
  - `daily_max_readings` follows the steps in design §5.2: check `start > end` (`ValueError`), look up the station in the same session, check the measure (`MeasureNotFoundError`), and return `[]` if the station has no measures.
  - Then run the daily statement with `r.station_id = :station_id AND t.station_id = :station_id`, an expanding `measure_ids` parameter, half-open UTC bounds, the NaN and infinity filter, and `GROUP BY day, t.measure ORDER BY day, t.measure`.
  - Map each row to `DailyReading`.
  - _Requirements: R3.1 to R3.14, R4.1_
  - _Depends on: 8_

- [x] **10. Unit test for `SqlStationReadModel` without a database**
  - `tests/unit/views/test_sql.py`: `start > end` raises `ValueError` and never calls the session factory (a factory that fails the test if called).
  - _Requirements: R3.12_
  - _Depends on: 9_

- [x] **11. Add the fake read model and its tests**
  - `tests/fakes.py`: `FakeStationReadModel(stations, readings)`, as in design §6. It raises `ValueError` for two stations with one reference, sorts the same way, raises the same errors in the same order, and filters to inclusive dates.
  - `tests/unit/views/test_fake.py` covers each of those.
  - _Requirements: R6.4_
  - _Depends on: 5_

- [x] **12. Integration tests: stations**
  - `tests/integration/views/test_sql_read_model.py`, using `read_only_session_factory`.
  - The list: contents, order, T1004 once as "Kingsmead (first)" with a warning, T1006 with no measures. T1001's detail equals a hand-built `StationDetail`. Sentinels on T1002 and T1003. Every summary equals `get_station(ref).summary()`. An unknown reference raises.
  - Inserted cases, on a `sessionmaker` bound to the test `connection` with `join_transaction_mode="create_savepoint"`: an invalid range is listed with `None`; a blank-label station is absent; a duplicate measure row is reduced to one measure. Each logs a warning.
  - _Requirements: R7.1, R7.3, and R1, R2, R4, R5 by test_
  - _Depends on: 8_

- [x] **13. Integration tests: daily maximum**
  - Measure 101, 1 to 3 Dec, gives `[(1 Dec, 0.90), (2 Dec, 0.40)]`. T1002, 1 to 3 Dec, gives only 1.10 on 1 Dec (reading 1007 counts nowhere).
  - All measures of T1001 on 1 Dec give level 0.90 and flow 12.50, ordered by measure id. `start == end == 2 Dec` gives 0.40. A range with no readings gives `[]`.
  - Errors: T1002 with measure 101's id raises `MeasureNotFoundError`, and an unknown reference raises `StationNotFoundError`.
  - Time zone: an engine with `connect_args={"options": "-c TimeZone=Pacific/Auckland"}` gives the same maxima.
  - Inserted: NaN and `+Infinity` readings leave 1 Dec at 0.90. A reading on a duplicate type row of measure 101 counts towards measure 101.
  - _Requirements: R7.1 to R7.3, and R3 by test_
  - _Depends on: 9, 17_

- [x] **14.\* Integration test: the daily query uses an index**
  - In the test's transaction, `SET LOCAL enable_seqscan = off`, then `EXPLAIN` the daily statement with seed parameters, and assert that the plan names an index on `station_reading`.
  - _Requirements: R3.14_
  - _Depends on: 9_

- [x] **15.\* Integration test: the list is one query**
  - A `before_cursor_execute` listener on the test engine counts the statements during `list_stations()`. Exactly one, before and after inserting extra stations and measures.
  - _Requirements: R1.4, R7.6_
  - _Depends on: 8_

- [x] **16.\* Integration test: the fake agrees with PostgreSQL**
  - `tests/integration/views/test_read_model_agreement.py`: build a `FakeStationReadModel` from hand-written DTOs and daily maxima matching `seed.sql`, then parametrise the list, detail, daily and error cases over both implementations.
  - _Requirements: R7.5_
  - _Depends on: 11, 12, 13_

- [x] **17. Update the comments in `db/seed.sql`**
  - Reading 1007's comment: it is left out because its station ids disagree. The expected maxima line: 0.90 on 1 Dec and 0.40 on 2 Dec for measure 101. The case list matches. No rows change, so `test_database_fixture.py` still passes.
  - _Requirements: R7.1 (design §9)_
  - _Depends on: none_

- [x] **18. Documentation and ADR 0003**
  - **README:** a "Read model" paragraph, the import-linter change, and a "Performance" note with the `CREATE INDEX CONCURRENTLY ... (station_id, time_stamp) INCLUDE (...)` command and the `EXPLAIN (ANALYZE, BUFFERS)` check (design §5.4).
  - **`docs/PORT_PLAN.md`:** feature 3's layer is `views/`. Section 3: either-bound and either-coordinate sentinels, readings need both station ids to agree, and the missing index is `(station_id, time_stamp)`. Section 4 lists that index. Features 4 and 5: test with `tests.fakes.FakeStationReadModel`, and wire `SqlStationReadModel` in the lifespan.
  - **ADR 0003** (`docs/adr/0003-read-model-dtos.md`): views return DTOs built from domain value objects, `views` is its own layer, bad rows are skipped and logged, and a reading needs both station ids to agree for the index. Add it to `docs/adr/README.md`.
  - No mention of anything outside the project itself.
  - _Requirements: R8.4, R3.14_
  - _Depends on: 13_

- [x] **19. Final checks**
  - In the container: `make check` (Ruff, mypy strict, `lint-imports`, unit tests with overall coverage of at least 90%, domain at 100%) and `make test-integration` on PostgreSQL 18.
  - If overall coverage is under 90% because `sql.py` is covered only by integration tests, first see whether `sql.py` can be thinner. If not, prepare a `ci.yml` that combines coverage from both jobs, and attach it for Shane (R8.5).
  - Copy the files to the repo. Shane runs `make check` and `make test-integration` on the Mac. Then one squashed commit when Shane says so.
  - _Requirements: R8.1, R8.2, R8.5_
  - _Depends on: 1 to 13, 17, 18 (and 14 to 16 if done)_

---

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 List stations | 3, 6, 8, 12, 15* |
| R2 Get one station | 3, 6, 8, 12 |
| R3 Daily maximum | 5, 9, 10, 13, 14* |
| R4 Duplicate references | 6, 7, 9, 12 |
| R5 Sentinels and invalid rows | 6, 7, 12 |
| R6 Read model interface | 1, 2, 3, 4, 5, 8, 11 |
| R7 Tests | 4, 7, 12, 13, 15*, 16*, 17 |
| R8 Quality gates and docs | 2, 18, 19 |

## Code review fixes (2026-12-17)

- [x] The daily query orders measure ids with `COLLATE "C"`, so the order matches Python and the fake on any database collation. Integration test switches the column to an ICU collation to prove it.
- [x] The daily query groups by the day expression, not the `day` alias.
- [x] The DTOs reject blank optional text, as the domain entities do; the domain's `require_optional_text` is now public.
- [x] `check_date_range` in `port.py` is shared by the SQL read model and the fake, and also rejects `datetime`s.
- [x] The fake rejects two daily maxima for one measure on one day.
- [x] A duplicate reference falls through to the next lowest id if the safety net rejects the lowest.
- [x] Integration test: a duplicate station's readings don't count for the reference.
- [x] README: the `EXPLAIN` command now matches the real query, and a note on recovering from an `INVALID` concurrent index build.
