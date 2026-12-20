# Requirements: Station Search

**Feature:** `station-search`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-20.
**Builds on:** `station-read-model` (feature 3), `stations-api` (feature 4), merged
**Pairs with:** the React frontend's `station-search` feature (separate repository), which puts a search box with autocomplete on the home page and is specified after this contract is approved

## Introduction

This feature adds one endpoint that finds stations from a few typed characters, fast enough to drive an autocomplete box as the user types:

- `GET /api/v1/search/stations?q=<text>&limit=<n>`

It returns a short, ranked list of matching stations, each with enough to show a result row (name, river, town, what it measures, so the frontend can pick the same icon as the map) and the `reference` the frontend needs to open the station page (`/station?ref=<reference>`).

Today the only way to find a station is to pan the map. The station list endpoint (`GET /api/v1/stations`) returns every station with only its reference, label and location, so a client can't search by river or town without the full detail of every station, and it sends a few thousand stations to answer a question that needs ten.

Searching doesn't go to the database on every keystroke. The API keeps a small in-memory copy of the searchable station fields (the search index), loads it from the database through the `StationReadModel` port, refreshes it every few minutes, and matches in Python against that copy. A few thousand stations is well under a megabyte, and a scan over it takes a few milliseconds.

The endpoint and reuses what feature 4 set up: the read model dependency, Problem Details, `503` when the database is down, CORS, `HEAD`, and `ETag` caching.

### Which fields to search

The Java ingestor stores these station columns (see `db/schema.sql`). The Environment Agency's station records have more fields (catchment, grid reference, WISKI id, RLOI id), but the ingestor doesn't keep them, and this API can't add columns (ADR 0002: the Java ingestor owns the schema).

| Column | Example (EA data) | Searched? | Why |
| --- | --- | --- | --- |
| `label` | `Kingston`, `Sunbury Lock` | **Yes** | What people call the station. The main thing users will type. |
| `river_name` | `River Thames` | **Yes** | "Show me stations on the Wye" is the second most likely search. |
| `town` | `Kingston upon Thames` | **Yes** | Users search for where they live; the label often isn't the town. |
| `station_reference` | `3400TH`, `E2043` | **Yes**, from the start only | Lets someone who already knows a station (from the EA website or a link) jump straight to it. Matching inside a code would give noise. |
| `ea_area_name`, `ea_region_name` | `Thames`, `South East` | No | Too broad: one area holds hundreds of stations, so a match says nothing useful in a ten-row list. A filter could use them later. |
| Measure `parameter`, `qualifier` | `level`, `Stage` | No | Not names. Shown in each result instead, so the user can tell a level gauge from a rain gauge. |

Many EA stations, rain gauges above all, have no river or town, so a search must work when those are missing.

### In scope

- `GET /api/v1/search/stations` with `q` and `limit`
- Case-insensitive word-prefix matching over label, river and town, and prefix matching on the reference
- Ranking so the most likely station comes first, then a stable order
- A new read model query on the `StationReadModel` port that returns every station's searchable fields, with SQL and fake implementations
- An in-process search index cache with a time to live from settings, and the matching and ranking in plain Python
- A response schema, OpenAPI documentation, Problem Details for bad input, `ETag` caching
- Unit tests against the fake, integration tests against the seeded database, extra seed stations for search cases

### Out of scope (later, or never)

- The search box itself (the frontend feature)
- Fuzzy or typo-tolerant matching, accent folding, and full-text search (Draft decision 4)
- A shared cache across processes (Redis or similar): each API process keeps its own copy
- Searching places that aren't stations (postcodes, towns via a geocoder) and "stations near me"
- Filters by area, region or station type, and pagination beyond `limit`
- Search analytics, rate limiting, authentication
- Changing the database or the existing endpoints

---

## Requirements

### Requirement 1: Search stations

**User story:** As someone looking for a river level, I want to type part of a station's name, its river or its town and get matching stations straight away, so that I can find my station without hunting on the map.

**Acceptance criteria**

1. WHEN a client sends `GET /api/v1/search/stations?q=<text>` THEN the API SHALL respond `200` with the stations that match `q` (Requirement 2), ranked (Requirement 3), at most `limit` of them (Requirement 4).
2. WHEN no station matches THEN the API SHALL respond `200` with an empty result list, not `404`.
3. The search SHALL cover every station the station list covers, including stations with no measures, no location, no river or no town. A station with no location SHALL still be returned, with `location` set to `null`: the station page works without one.
4. WHEN two stations share a reference THEN the search SHALL return that reference once, for the same station `GET /api/v1/stations/{reference}` returns (the lowest id), so that every result opens the station it showed.
5. The search SHALL run against the cached search index (Requirement 7), not query the database on every request.

### Requirement 2: Matching rules

**User story:** As a user typing into a search box, I want matches that behave like other search boxes I use, so that the results make sense after two or three letters.

**Acceptance criteria**

1. Matching SHALL ignore case: `thames`, `THAMES` and `Thames` SHALL give the same results.
2. `q` SHALL be trimmed, and runs of whitespace inside it treated as one space, before matching.
3. A station SHALL match a term WHEN its label, river name or town has a word that starts with the term, OR its reference starts with the term. Words are split at spaces, hyphens, apostrophes, brackets, slashes and other punctuation, so `upon` matches `Kingston upon Thames` and `mary` matches `St Mary's Bridge`.
4. WHEN `q` has more than one term THEN a station SHALL match only IF every term matches (in any of the searched fields), so that `wye ross` finds the station on the River Wye at Ross-on-Wye and narrows the list as the user types.
5. A term SHALL NOT match the middle of a word: `ton` SHALL NOT match `Kingston`.
6. Every character in `q` SHALL be matched literally: `%`, `_`, `*`, `\` and regex characters have no special meaning.
7. Area, region and measure fields SHALL NOT be searched.

### Requirement 3: Ranking

**User story:** As a user, I want the station I most likely mean at the top, so that I can usually pick the first result.

**Acceptance criteria**

1. Results SHALL be ordered by how well they match, best first, in these tiers:
   1. The reference equals `q` (ignoring case).
   2. The label starts with `q`.
   3. A word of the label starts with `q`.
   4. The town or river name starts with `q`, or a word of either does.
   5. The reference starts with `q`.
   6. Any other match (only possible with several terms spread across fields).
2. Within a tier, results SHALL be ordered by label ignoring case, then by reference, in code point order, so that the same query always gives the same order.
3. The ranking SHALL be computed before `limit` is applied, so the top results are the best of all matches, not the first rows found.

### Requirement 4: Query parameters

**User story:** As a client developer, I want clear limits on the query, so that I know when to call and what I'll get back.

**Acceptance criteria**

1. `q` SHALL be required. WHEN it is missing, or shorter than 2 characters after trimming, THEN the API SHALL respond `422` as Problem Details (Draft decision 3).
2. WHEN `q` is longer than 100 characters THEN the API SHALL respond `422`.
3. `limit` SHALL be optional, default 10, and SHALL be an integer from 1 to 25. Any other value SHALL be a `422`.
4. WHEN `q` holds a control character (including NUL) THEN the API SHALL respond `422`, never `500`.
5. A repeated or unknown query parameter SHALL be a `422`, as in feature 5.
6. The response SHALL echo the normalised `q` and the `limit` used, so that a client can drop a response that arrives after a newer one has been sent.

### Requirement 5: Response shape

**User story:** As the React frontend, I want each result to carry what a result row shows and what the station page needs, so that I can draw the list and navigate without another request.

**Acceptance criteria**

1. The body SHALL be an object holding `query`, `limit`, `total` and `results`. `total` SHALL be the number of stations that match, before `limit` is applied, so that the frontend can say "Showing 8 of 42, keep typing" (Draft decision 8).
2. Each result SHALL hold the station's `reference`, `label`, `town`, `river_name`, `location` and `measures`, with the same meanings, `null` rules and field shapes as `GET /api/v1/stations/{reference}` and the station list (feature 4, Requirements 1 and 2). `measures` SHALL be the short form (`id`, `parameter`, `qualifier`), in the read model's order, so the frontend can pick the station's icon as it does on the map.
3. Each result SHALL hold `matched_on`: which field the best match was in (`reference`, `label`, `town` or `river_name`), so that the frontend can show why a station matched, for example by highlighting the river when the label didn't match.
4. The response schema SHALL follow feature 4's rules: snake_case, every field always present, extra fields rejected, built by an explicit mapping from a read model DTO.
5. The response SHALL NOT include fields the result row doesn't need (typical range, area, region, full measure detail).

### Requirement 6: Speed

**User story:** As a user, I want results to update as fast as I type, so that the box feels instant.

**Acceptance criteria**

1. WHEN the search index is loaded and fresh THEN a search SHALL NOT touch the database.
2. WITH the full EA station set loaded (a few thousand stations) THEN the server time for a search against a loaded index SHALL be under 20 ms at the 95th percentile on Shane's Mac, measured once and recorded in the README.
3. The feature SHALL NOT need a new index, extension or any other database change (ADR 0002).
4. Responses SHALL carry `ETag` and `Cache-Control` like the other read endpoints, so that the browser can reuse a result when the user types back to an earlier query.

### Requirement 7: Search index cache

**User story:** As the operator of the API, I want search to read the stations from the database only every few minutes, so that a user typing a dozen letters doesn't cost a dozen database queries.

**Acceptance criteria**

1. The API SHALL keep one search index per process: every station's reference, label, town, river name, location and short measures, with the words used for matching worked out once at load time.
2. The index SHALL be loaded on the first search, not at startup, so that the app still starts, and `/health` still answers, when the database is down.
3. WHEN the index is older than its time to live THEN the next search SHALL reload it from the read model. The time to live SHALL come from a setting (`RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS`), default 300 seconds, so that a new station appears in search within five minutes, in line with the 15-minute data cadence.
4. WHEN several requests find the index missing or stale at the same time THEN only one of them SHALL reload it; the others SHALL wait for that load, or use the stale copy, rather than each querying the database.
5. IF a reload fails because the database can't be reached AND a previous copy exists THEN the API SHALL keep serving the previous copy, log a warning, and try again on a later request (not on every request, so an outage doesn't add a failed query per keystroke).
6. IF the database can't be reached AND no copy has ever loaded THEN the search SHALL respond `503`.
7. A time to live of `0` SHALL turn the cache off, loading the index on every search, for tests and debugging.
8. The cache SHALL hold only station data that is public in the API already, and SHALL NOT grow with the number of distinct queries.
9. The station list and station detail endpoints SHALL keep their current behaviour (no cache), so their freshness doesn't change.

### Requirement 8: Errors

**User story:** As a client, I want search failures reported like every other API error, so that the frontend handles them in one place.

**Acceptance criteria**

1. Bad input SHALL be a `422` Problem Details with the individual errors in `errors`, from the existing handler.
2. WHEN the database can't be reached THEN the API SHALL respond `503` as Problem Details, as the other endpoints do.
3. Errors SHALL send `Cache-Control: no-store` and no `ETag`.
4. CORS SHALL allow the frontend's origins on the new endpoint, including on its errors, from the existing settings.

### Requirement 9: Read model

**User story:** As a maintainer, I want the search index loaded through the read model port, so that the API stays free of SQL and the tests stay fast.

**Acceptance criteria**

1. `StationReadModel` SHALL gain a method that returns every station's searchable fields as DTOs, one per reference (lowest id), in one SQL statement.
2. `SqlStationReadModel` and `FakeStationReadModel` SHALL both implement it. The matching and ranking SHALL be plain Python outside the read model, shared by both, so there is only one copy of the rules.
3. The DTO SHALL be built from the domain value objects, like the existing DTOs, and SHALL skip and log an invalid row as the station list does.
4. Import-linter SHALL keep passing: the entrypoints import neither SQLAlchemy nor psycopg.

### Requirement 10: Testing

**User story:** As a maintainer, I want the matching and ranking rules pinned by tests, so that a change can't quietly change what users find.

**Acceptance criteria**

1. Unit tests against the fake SHALL cover: each searched field, case, word-prefix versus mid-word, several terms, every ranking tier, ties, `limit`, no results, missing river and town, punctuation in names, wildcard characters in `q`, and every `422` case.
2. Unit tests SHALL cover the cache with a controllable clock: first load, reuse while fresh, reload after the time to live, one reload for concurrent requests, serving the stale copy when a reload fails, `503` with no copy, and a time to live of `0`.
3. A test SHALL check the exact JSON of one response, field for field.
4. Integration tests SHALL load the index from the seeded PostgreSQL database and check that it holds the same stations as the fake, and run a few searches end to end.
5. The seed data SHALL gain stations for the search cases (shared words across label, river and town, punctuation, no river or town), without changing what the existing tests expect.
6. The Bruno collection SHALL gain requests for a search, no results, and a `422`.

### Requirement 11: Quality gates and documentation

**User story:** As a maintainer, I want this feature to meet the same bar as the rest of the code, so that the project stays consistent.

**Acceptance criteria**

1. All new code SHALL pass `mypy --strict`, Ruff and `lint-imports` with no new blanket ignores.
2. `make check` SHALL pass without a database, with coverage at or above 90% and the domain at 100%. `make test-integration` SHALL pass against PostgreSQL 18.
3. The README SHALL document the endpoint with an example `curl` and response, the matching rules, the cache setting and the measured speed.
4. Any ADR the design calls for (for example on searching an in-process index instead of the database) SHALL be added to `docs/adr/`.
5. Changes to the `Makefile` or `.github/workflows/ci.yml`, if any, SHALL be supplied as files for Shane to copy.
6. Repository content SHALL describe the project on its own terms only.

---

## Decisions (Shane, 2026-12-20, all accepted; decision 5 changed to a cache)

1. **Path `/api/v1/search/stations`.** Not `/api/v1/stations/search`, which would sit beside `/stations/{reference}` and make `search` a reference no station could ever have. Not a `q` filter on `GET /api/v1/stations`, because that endpoint returns the short list shape, without river or town, and is meant to return everything. The `/search/` prefix leaves room for searching rivers later.
2. **Fields: label, river, town, and reference from the start.** Area, region and measure types are not searched (see the table above).
3. **At least 2 characters, else `422`.** One letter matches most stations and tells the user nothing. The frontend won't call until two characters are typed, so a shorter `q` is a client bug and should say so. The alternative is `200` with an empty list.
4. **Word-prefix matching, no fuzzy matching.** Word-prefix matching covers how people type into autocomplete. Typo tolerance can be a later feature; with the index in Python it no longer needs a database extension, so it's a smaller step than it was.
5. **Cache the search index in the process, refreshed every 5 minutes (Shane, 2026-12-20).** Shane was concerned that querying the database on every keystroke means a lot of database calls. The API keeps the searchable fields of every station in memory and reloads them at most once per time to live, so typing costs no database calls. Caching the index, rather than individual query results, means every query is served from memory, the cache can't grow with what users type, and the rules live in one place in Python. The cost: a new station takes up to 5 minutes to appear in search, and each API process holds its own copy (well under a megabyte).
6. **Default 10 results, at most 25.** Ten fits a dropdown without scrolling; 25 leaves room for a "more results" view later without a contract change.
7. **`matched_on` in each result.** Small, and lets the frontend show "River Wye" in bold when the user typed `wye`, which makes results easier to scan. It can be dropped if Shane prefers a leaner contract.
8. **`total` matches in the response.** The frontend asked for it, to show "Showing 8 of 42, keep typing". It costs a window count in the same statement. A plain `has_more` flag would be cheaper but less useful.
