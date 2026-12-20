# Implementation Plan: Station Search

**Feature:** `station-search`
**Stage:** 3 of 3 (Implementation Planning). Approved 2026-12-20 (implement all tasks, optional ones included).
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-20
**Status:** All 19 tasks implemented 2026-12-20, optional ones included. `make check` (741 tests, 98% coverage) and `make test-integration` (105 tests, PostgreSQL 18) pass, and the Bruno collection runs clean against the seed data. Still to do on the Mac: `make check`, `make test-integration` and `scripts/search_benchmark.py --live`, whose figure goes in the README.

Tasks marked with `*` are optional. Each task lists the requirements it covers (`R7.4` means Requirement 7, criterion 4) and the tasks that must come first. Work happens on `feature/station-search`, branched from `main` at `efa72df` (features 1 to 5 and the Bruno collection merged). Nothing is committed or pushed until Shane says so. Shane prefers one squashed commit per feature.

Checks run in the cloud container and the files are copied to the repo, as for earlier features. The integration tests use the container's own PostgreSQL 18; Shane then runs `make test-integration` and the benchmark once on the Mac. The only config change is the import-linter contract in `pyproject.toml`; no `Makefile`, `ci.yml` or pre-commit changes are expected.

```mermaid
graph LR
  T1[1 setting] --> T10[10 wiring + route]
  T2[2 DTO] --> T3[3 port, SQL, fake]
  T2 --> T4[4 search index]
  T4 --> T5[5 index tests]
  T3 --> T6[6 cache]
  T4 --> T6
  T6 --> T7[7 cache tests]
  T8[8 move name checks] --> T9[9 query dependency]
  T4 --> T9
  T2 --> T11[11 schemas]
  T4 --> T11
  T6 --> T10
  T9 --> T10
  T11 --> T10
  T10 --> T12[12 API tests]
  T10 --> T13[13* OpenAPI test]
  T3 --> T14[14 seed + agreement]
  T10 --> T15[15 end-to-end]
  T14 --> T15
  T10 --> T16[16* Bruno]
  T4 --> T17[17* benchmark]
  T15 --> T18[18 docs + ADR]
  T18 --> T19[19 final checks]
```

---

## Tasks

- [x] **1. Add the `search_index_ttl_seconds` setting**
  - In `config.py`, add `search_index_ttl_seconds: int = Field(default=300, ge=0)` with a comment: how long a loaded search index is used before reloading; `0` reloads on every search.
  - Extend `tests/unit/test_config.py`: default 300; `0` accepted; `-1` rejected; read from `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS`.
  - _Requirements: R7.3, R7.7_
  - _Depends on: none_

- [x] **2. Add the `SearchableStation` DTO**
  - In `views/dtos.py`, add the frozen, slotted, keyword-only `SearchableStation` (design §4) with the same validation as the other DTOs, and `StationDetail.searchable()`.
  - Export it from `views/__init__.py`.
  - Tests in `tests/unit/views/test_dtos.py`: valid and blank fields rejected, duplicate measure ids rejected, measures copied to a tuple, `searchable()` keeps the measure order.
  - _Requirements: R5.2, R9.3_
  - _Depends on: none_

- [x] **3. Add `list_searchable_stations()` to the port, SQL and fake**
  - `views/port.py`: abstract method with a docstring (one per reference, lowest id, ordered by reference; raises `ReadModelUnavailableError`).
  - `views/sql.py`: run the existing `_LIST_STATIONS` statement through `_stations(...)` and map each detail with `searchable()`, inside `_availability.translate()`. No new SQL.
  - `tests/fakes.py`: return `searchable()` of each station, ordered by reference.
  - Any other `StationReadModel` subclass in the tests (the failing and counting stubs in `tests/unit/entrypoints/conftest.py`) gains the method.
  - _Requirements: R1.3, R1.4, R9.1, R9.2, R9.3_
  - _Depends on: 2_

- [x] **4. Write the search index in `views/search.py`**
  - Framework-free (design §4, §5): `words`, `normalise_query`, `query_terms`, `MatchedOn`, `SearchHit`, `SearchResult`, the private `_Entry`, and `SearchIndex` with `build`, `search(terms, limit)` and `__len__`.
  - Entries are built once and sorted by `(label.casefold(), reference)`. `search` checks every term against label, town, river and reference, assigns the tier and `matched_on` from the design's table, counts `total`, and takes the best `limit` with `heapq.nsmallest` on `(tier, position)`.
  - Raises `ValueError` for no terms or `limit < 1`.
  - In `pyproject.toml`, add `river_levels.views.search` to the "framework-free" import-linter contract.
  - _Requirements: R1.1, R1.2, R2.1 to R2.7, R3.1 to R3.3, R5.3, R9.2_
  - _Depends on: 2_

- [x] **5. Test the search index**
  - New `tests/unit/views/test_search.py`, parametrised where it helps (design §10): word splitting on punctuation, digits, `ß` and empty text; normalising whitespace; term dedupe; each searched field; case; word start versus mid-word (`ton` and `Kingston`); several terms across fields; reference prefix only; area, region and measures never match; `%`, `_`, `*`, `\` literal; every tier, each with a pair of stations proving the order; ties by label then reference, ignoring case; `total` beyond `limit`; no matches; stations with no town, river, location or measures; `matched_on` for every tier; the `ValueError`s.
  - _Requirements: R10.1_
  - _Depends on: 4_

- [x] **6. Write the cache in `views/search_cache.py`**
  - `CachedSearchIndex(read_model, *, ttl_seconds, retry_seconds=30.0, clock=time.monotonic)` with `current()`, following design §6 steps 1 to 6: lock-free fresh path, stale copy while another thread loads, block only when there's no copy, back-off after a failed reload, stale-on-`ReadModelUnavailableError`, re-raise with no copy, other errors propagate and keep the old copy.
  - Log the first failure of an outage as a warning, repeats at debug, and recovery once at info. Messages hold no connection details.
  - Time to live counts from the end of a load. `ttl_seconds=0` reloads every time.
  - Export it from `views/__init__.py`; add the module to the framework-free import-linter contract.
  - _Requirements: R6.1, R7.1 to R7.9, R8.2_
  - _Depends on: 3, 4_

- [x] **7. Test the cache**
  - New `tests/unit/views/test_search_cache.py` with a fake clock and a counting stub read model: first call loads; reuse while fresh; reload after the time to live; time to live from the end of the load; `ttl=0`; down with no copy raises `ReadModelUnavailableError`; down with a copy returns it, logs one warning (`caplog`) and doesn't retry before `retry_seconds`; recovery logs once; another exception propagates and keeps the old copy.
  - Concurrency: a stub that blocks on a `threading.Event`, eight threads, exactly one load; with no copy all threads get the new index; with a stale copy the others get the stale one straight away.
  - _Requirements: R10.2_
  - _Depends on: 6_

- [x] **8. Move the parameter name check to `query_parameters.py`**
  - New `entrypoints/api/query_parameters.py` with `parameter_name_errors(items, allowed)`. The unknown-parameter message lists the allowed names, so feature 5's text stays as it is ("expected start, end or measure").
  - `readings_query.py` uses it. Feature 5's tests pass unchanged.
  - _Requirements: R4.5_
  - _Depends on: none_

- [x] **9. Write the query dependency in `search_query.py`**
  - New `entrypoints/api/search_query.py` (design §7): `SearchQuery(text, terms, limit)`, `search_query` dependency, `SearchQueryDep`, `MIN_QUERY_LENGTH = 2`, `MAX_QUERY_LENGTH = 100`, `DEFAULT_LIMIT = 10`, `MAX_LIMIT = 25`.
  - `q` and `limit` arrive as plain strings. Checks run in the design's order and are collected into one `RequestValidationError`: names, control characters, length after normalising, no terms, `limit` digits-only and range.
  - Each parameter gets an OpenAPI `description` that states the rules. No message contains the submitted value.
  - _Requirements: R2.2, R4.1 to R4.5, R8.1_
  - _Depends on: 4, 8_

- [x] **10. Wire the cache and add the route**
  - `app.py`: in the lifespan, build `CachedSearchIndex(read_model, ttl_seconds=settings.search_index_ttl_seconds)` into `app.state.station_search`; include the new router under `/api/v1`.
  - `dependencies.py`: `get_station_search` and `StationSearchDep`.
  - Move `READ_METHODS` to `routes/__init__.py`; `routes/stations.py` imports it from there.
  - New `routes/search.py`: router with `prefix="/search"`, tag `search` and `COMMON_PROBLEM_RESPONSES`; `search_stations` on `GET` and `HEAD` with `CACHED_RESPONSES`, as in design §9.
  - _Requirements: R1.1, R6.1, R6.4, R7.2, R8.2 to R8.4_
  - _Depends on: 1, 6, 9, 11_

- [x] **11. Add the response schemas**
  - In `schemas.py`: `StationSearchResult.from_hit` and `StationSearchResponse.from_result(query, result)` (design §8), reusing `LocationSchema`, `MeasureSummarySchema` and `_location`, with an OpenAPI example drawn from the seed stations.
  - Extend `tests/unit/entrypoints/test_schemas.py`: every field mapped, `null`s, extra fields rejected, immutable.
  - _Requirements: R5.1 to R5.5_
  - _Depends on: 2, 4_

- [x] **12. Test the endpoint through the app**
  - `tests/unit/entrypoints/conftest.py`: override `get_station_search` with a `CachedSearchIndex` over the fake (and the failing stub for `503`).
  - New `tests/unit/entrypoints/test_search_stations.py`: a search; no results; one whole response pinned field for field; `limit` default and bounds; every `422` in design §7, none echoing the input; the read model is never called for a `422`; `503` with no copy; `HEAD`; `ETag`, `304` on a match, no `ETag` and `no-store` on errors; CORS on a `200` and a `422`.
  - _Requirements: R1, R4, R5, R6.4, R8, R10.1, R10.3_
  - _Depends on: 10_

- [x] **13\*. Test the OpenAPI document**
  - Extend `tests/unit/entrypoints/test_openapi.py`: `/api/v1/search/stations` listed with `200`, `304`, `422`, `503` as Problem Details, and its `q` and `limit` parameters; no `HEAD` operation.
  - _Requirements: R11.1_
  - _Depends on: 10_

- [x] **14. Add the search seed stations and the agreement test**
  - `db/seed.sql`: stations 7 to 10 (T1007 Ross-on-Wye, T1008 St Mary's Bridge, T1009 Wyebridge, T1010 Kingston) with their measures, as in design §10. Update the header comment's case list, and move the sequences past the new ids.
  - `tests/integration/views/seed_data.py`: expected DTOs for the four; `STATIONS` grows by them. Fix any existing test that hard-codes the station count, and nothing else.
  - `test_read_model_agreement.py`: `list_searchable_stations()` gives the same result from SQL and the fake.
  - _Requirements: R9.1, R10.4, R10.5_
  - _Depends on: 3_

- [x] **15. Test end to end against PostgreSQL**
  - New `tests/integration/api/test_search_api.py`, marked `integration`, through the real lifespan: searches by label, river, town, reference and two terms (`wye ross`), with one response checked as literal JSON against the seed.
  - Run `make test-integration` on the container's PostgreSQL 18.
  - _Requirements: R10.4_
  - _Depends on: 10, 14_

- [x] **16\*. Add Bruno requests**
  - `api-collection/search/`: `folder.bru`, a search (`q=wye`) asserting `200` and `total`, a no-results search, and a `q=a` `422`.
  - _Requirements: R10.6_
  - _Depends on: 10_

- [x] **17\*. Write the search benchmark**
  - `scripts/search_benchmark.py`: generate a few thousand stations shaped like EA names (or, with `--live`, load them through `SqlStationReadModel` from `RIVER_LEVELS_DATABASE_URL`), build the index, run a few hundred typical queries, and print p50 and p95 of `search()` and the index build time.
  - Not part of `make check` or CI. Shane runs it once with `--live` on the Mac; the figure goes in the README.
  - _Requirements: R6.2_
  - _Depends on: 4_

- [x] **18. Update the docs and add ADR 0006**
  - `README.md`: the endpoint with an example `curl` and response, the matching and ranking rules in short, the cache setting, the staleness bound, and the measured speed (from task 17, or "to be measured" until Shane runs it).
  - `.env.example`: `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS`.
  - `docs/adr/0006-search-in-memory-index.md` (design §11) and its row in `docs/adr/README.md`.
  - Tick the `docs/OVERVIEW.md` roadmap if it mentions search; otherwise leave it.
  - _Requirements: R11.3, R11.4, R11.6_
  - _Depends on: 15_

- [x] **19. Final checks**
  - `make check` (Ruff, mypy `--strict`, import-linter, tests, coverage at or above 90%, domain 100%) and `make test-integration` pass in the container.
  - Search all changed files for anything that frames the project for an outside audience.
  - Copy the files to the repo and tick this list. Shane runs `make check`, `make test-integration` and the benchmark on the Mac. Then one squashed commit when Shane says so.
  - _Requirements: R11.1, R11.2, R11.5, R11.6_
  - _Depends on: 1 to 12, 14, 15, 18 (and 13, 16, 17 if done)_

---

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 Search stations | 3, 4, 10, 12 |
| R2 Matching rules | 4, 5, 9 |
| R3 Ranking | 4, 5 |
| R4 Query parameters | 8, 9, 12 |
| R5 Response shape | 2, 11, 12 |
| R6 Speed | 6, 10, 17* |
| R7 Search index cache | 1, 6, 7, 10 |
| R8 Errors | 9, 10, 12 |
| R9 Read model | 2, 3, 4, 14 |
| R10 Testing | 5, 7, 12, 14, 15, 16* |
| R11 Quality gates and docs | 13*, 18, 19 |
