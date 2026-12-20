# Design: Station Search

**Feature:** `station-search`
**Stage:** 2 of 3 (Design). Approved 2026-12-20 (all choices in section 13 accepted; search stays in `views/`).
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-20 (decision 5 changed to an in-process cache)

## 1. Overview

This feature adds `GET /api/v1/search/stations?q&limit`. A request never queries the database while the search index is fresh. The new pieces are:

- **one DTO and one port method**: `SearchableStation` and `StationReadModel.list_searchable_stations()`. The SQL version reuses the station list's existing statement and row mapping, so the feature adds **no new SQL**.
- **a pure search module**, `views/search.py`. It builds a `SearchIndex` from the searchable stations, with each name split into words once at build time, and answers `search(query, limit)` with the total and the ranked hits. It has no clock, no I/O and no framework.
- **a cache**, `views/search_cache.py`. `CachedSearchIndex` holds the current `SearchIndex`, reloads it when its time to live runs out, lets only one thread load at a time, and keeps serving the old copy if a reload fails.
- **a query dependency**, `entrypoints/api/search_query.py`, that normalises `q`, checks `limit` and rejects repeated or unknown parameters, all as a `422`.
- **a new router**, `routes/search.py`, response schemas, and one setting, `search_index_ttl_seconds` (default 300).

Nothing changes in the domain, the existing endpoints, their SQL or their behaviour.

### Design principles

1. **One copy of the rules.** Matching and ranking live only in `views/search.py`. The SQL and fake read models only supply stations, so they can't disagree about what matches (Req 9.2).
2. **Everything is decided at build time if it can be.** Case-folded words and the label prefix text are worked out once per station when the index loads. A search then only compares prefixes.
3. **The cache is a separate object from the index.** The index is immutable and purely a function of its stations. The cache only decides *when* to build a new one. Each is tested on its own, the cache with a fake clock (Req 10.2).
4. **Validate before searching.** A bad `q` or `limit` is a `422` from the dependency, before the cache is touched, so a bad request never loads the index.
5. **Never echo the input in errors.** As in feature 5, `422` messages are fixed text.

---

## 2. Components

```mermaid
graph TD
  subgraph entrypoints/api
    ROUTE[routes/search.py<br/>search_stations]
    QUERY[search_query.py<br/>SearchQuery, search_query dependency]
    PARAMS[query_parameters.py<br/>parameter_name_errors - moved from readings_query]
    DEPS[dependencies.py<br/>+ get_station_search]
    SCHEMAS[schemas.py<br/>+ StationSearchResponse, StationSearchResult]
    CACHE[caching.py<br/>cached_json_response]
    APP[app.py<br/>lifespan builds CachedSearchIndex]
  end
  subgraph views
    SC[search_cache.py<br/>CachedSearchIndex]
    S[search.py<br/>SearchIndex, SearchHit, SearchResult, normalise_query, query_terms]
    PORT[port.py<br/>+ list_searchable_stations]
    DTOS[dtos.py<br/>+ SearchableStation]
    SQL[sql.py<br/>SqlStationReadModel]
  end
  CONFIG[config.py<br/>+ search_index_ttl_seconds]

  ROUTE --> QUERY
  ROUTE --> DEPS
  ROUTE --> SCHEMAS
  ROUTE --> CACHE
  QUERY --> PARAMS
  DEPS --> SC
  APP --> SC
  APP --> CONFIG
  SC --> S
  SC --> PORT
  S --> DTOS
  SQL --> PORT
```

`search.py` and `search_cache.py` are added to import-linter's "framework-free" contract beside `dtos`, `port` and `mapping`: no SQLAlchemy, psycopg, FastAPI, Pydantic or `river_levels.config`. The cache gets its time to live as a number, not the settings object.

### Files

| File | Change |
|---|---|
| `src/river_levels/config.py` | Add `search_index_ttl_seconds: int = Field(default=300, ge=0)` |
| `src/river_levels/views/dtos.py` | Add `SearchableStation`; add `StationDetail.searchable()` |
| `src/river_levels/views/port.py` | Add abstract `list_searchable_stations()` |
| `src/river_levels/views/sql.py` | Implement it with the existing list statement and `map_station_rows` |
| `src/river_levels/views/search.py` | New: normalising, word splitting, `SearchIndex`, ranking (sections 4 and 5) |
| `src/river_levels/views/search_cache.py` | New: `CachedSearchIndex` (section 6) |
| `src/river_levels/views/__init__.py` | Export the new names |
| `src/river_levels/entrypoints/api/query_parameters.py` | New: `parameter_name_errors(items, allowed)`, moved out of `readings_query.py` and given the allowed names |
| `src/river_levels/entrypoints/api/readings_query.py` | Use the moved helper; behaviour and messages unchanged |
| `src/river_levels/entrypoints/api/search_query.py` | New: `SearchQuery`, `search_query` dependency (section 7) |
| `src/river_levels/entrypoints/api/dependencies.py` | Add `get_station_search`, `StationSearchDep` |
| `src/river_levels/entrypoints/api/schemas.py` | Add `StationSearchResult`, `StationSearchResponse` (section 8) |
| `src/river_levels/entrypoints/api/routes/search.py` | New router, `prefix="/search"`, tag `search` |
| `src/river_levels/entrypoints/api/app.py` | Build `CachedSearchIndex` in the lifespan; include the router |
| `pyproject.toml` | Import-linter: add the two new modules to the framework-free contract |
| `tests/fakes.py` | `FakeStationReadModel.list_searchable_stations()` |
| `db/seed.sql`, `tests/integration/views/seed_data.py` | Search stations (section 10) |
| Tests | See section 10 |
| `README.md`, `.env.example` | Endpoint, matching rules, setting, measured speed |
| `api-collection/search/` | Bruno requests (Req 10.6) |
| `docs/adr/0006-search-in-memory-index.md` | New ADR (section 11) |

---

## 3. Request flow

```mermaid
sequenceDiagram
  participant C as Client
  participant F as FastAPI (search_query)
  participant R as search_stations
  participant X as CachedSearchIndex
  participant RM as StationReadModel
  C->>F: GET /api/v1/search/stations?q=Wye%20Ross&limit=8
  F->>F: normalise q, split terms, check limit, names
  alt invalid
    F-->>C: 422 problem, cache untouched
  else valid
    F->>R: SearchQuery("Wye Ross", terms, 8)
    R->>X: current()
    alt fresh index held
      X-->>R: SearchIndex (no database)
    else missing or stale, this thread wins the lock
      X->>RM: list_searchable_stations()
      RM-->>X: [SearchableStation] or ReadModelUnavailableError
      X-->>R: new index, or the stale one, or raise -> 503
    end
    R->>R: index.search(query, limit)
    R-->>C: 200 JSON + ETag + Cache-Control (or 304)
  end
```

---

## 4. The searchable station and the index

### DTO

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class SearchableStation:
    reference: str
    label: str
    town: str | None = None
    river_name: str | None = None
    location: Location | None = None
    measures: tuple[MeasureSummary, ...] = ()
```

Same validation as the other DTOs (`require_text`, `require_optional_text`, unique measure ids). `StationDetail.searchable()` builds one, like `summary()`.

`SqlStationReadModel.list_searchable_stations()` runs `LIST_STATIONS_SQL`, the statement the station list already uses (it selects town and river; the list just drops them in `summary()`), goes through `map_station_rows`, and calls `searchable()` on each detail. So one row per reference, lowest id, and invalid rows are skipped and logged exactly as in the list (Req 1.4, 9.3). A database outage raises `ReadModelUnavailableError` through the existing `_Availability`.

### Words

```python
_WORD_SEPARATORS = re.compile(r"[\W_]+")

def words(text: str) -> tuple[str, ...]:
    return tuple(w for w in _WORD_SEPARATORS.split(text.casefold()) if w)
```

`casefold()`, not `lower()`, so that `STRASSE` and `straße` both match `strasse`. Anything that isn't a letter or digit separates words: spaces, hyphens, apostrophes, brackets, slashes and full stops. So `Ross-on-Wye` is `ross on wye` and `St Mary's Bridge` is `st mary s bridge` (Req 2.3).

### Index entries

When the index is built, each station becomes an `_Entry`:

| Field | Value for `Ross-on-Wye` on the River Wye |
|---|---|
| `station` | the `SearchableStation` |
| `reference_key` | `"t1007"` (casefolded reference) |
| `label_text` | `" ross on wye"` (each word after one space) |
| `town_text` | `" ross on wye"` (empty when there's no town) |
| `river_text` | `" river wye"` (empty when there's no river) |
| `all_text` | the three joined, for the quick "does it match at all?" test |

Because words never contain spaces, a term starts a word of a field exactly when the field's text contains a space followed by the term. Each word-prefix test is then one `in` on a short string, which runs in C. (Implementation note, 2026-12-20: this replaced per-word tuples and `startswith` loops after the benchmark showed the loops were about four times slower. The rules are unchanged.)

The entries are kept in a tuple in tie-break order, label casefolded then reference, so ties need no extra sort (Req 3.2).

---

## 5. Matching and ranking

### Query normalising (in `search.py`, used by the dependency)

1. `normalise_query(raw)`: collapse every run of Unicode whitespace to one space and trim (Req 2.2). It does not change case; the echoed `query` keeps what the user typed.
2. `query_terms(normalised)`: `words(normalised)`, the same splitting as names. `ross-on-wye` gives three terms, so typing a hyphenated name still matches. Duplicate terms are dropped, keeping order.

Every character is compared literally with `str.startswith`. There is no pattern language at all, so `%`, `_`, `*` and `\` can't act as wildcards (Req 2.6). (`_` is a word separator, so `q=__` has no terms and is a `422`, section 7.)

### Does a station match?

A term matches a field when one of the field's words starts with it. For the reference, the casefolded reference starts with it (prefix of the whole code, not of words, Req 2.3). A station matches when **every** term matches at least one of label, town, river or reference (Req 2.4). `ton` never matches `kingston`, because only word starts are compared (Req 2.5). Area, region and measures aren't in the entry, so they can't match (Req 2.7).

### Tier and `matched_on`

`q_key = " ".join(terms)`. For a matching station, the first rule that holds gives its tier:

| Tier | Rule | `matched_on` |
|---|---|---|
| 1 | One term, and `reference_key == q_key` | `reference` |
| 2 | `label_text.startswith(" " + q_key)` | `label` |
| 3 | Every term matches a label word | `label` |
| 4 | Every term matches a town word, or every term matches a river word | `town` if the town rule holds, else `river_name` |
| 5 | One term, and `reference_key.startswith(q_key)` | `reference` |
| 6 | Any other match (terms spread over several fields) | the first of `label`, `town`, `river_name`, `reference` that the first term matches |

These are Requirement 3.1's tiers, stated in terms of the normalised words, so `st marys` ranks `St Mary's Bridge` in tier 3 even though the raw label doesn't start with it.

### Search

```python
@dataclass(frozen=True, slots=True)
class SearchHit:
    station: SearchableStation
    matched_on: Literal["reference", "label", "town", "river_name"]

@dataclass(frozen=True, slots=True)
class SearchResult:
    total: int
    hits: tuple[SearchHit, ...]

class SearchIndex:
    @classmethod
    def build(cls, stations: Iterable[SearchableStation]) -> "SearchIndex": ...
    def search(self, terms: Sequence[str], limit: int) -> SearchResult: ...
    def __len__(self) -> int: ...
```

`search` walks every entry once, keeps the matches as `(tier, position, hit)` and counts them for `total`. It takes the best `limit` with `heapq.nsmallest`. `position` is the entry's index in the sorted tuple, so ties keep label-then-reference order. Ranking happens before the limit (Req 3.3). With no terms it raises `ValueError`; the dependency never sends none.

Cost: a few thousand entries, each with a handful of words, is tens of thousands of `startswith` calls, a few milliseconds in CPython. Section 10 measures it against the 20 ms target (Req 6.2). The index holds only the DTOs plus short word tuples, well under a megabyte for the EA station set.

---

## 6. The cache: `CachedSearchIndex`

```python
class CachedSearchIndex:
    def __init__(
        self,
        read_model: StationReadModel,
        *,
        ttl_seconds: float,
        retry_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None: ...

    def current(self) -> SearchIndex: ...
```

State: `_index: SearchIndex | None`, `_loaded_at: float`, `_retry_at: float`, and a `threading.Lock` for loading. Routes are plain `def`, so FastAPI runs them in its thread pool, and a thread lock is the right tool.

`current()`:

1. **Fresh?** If `_index` is set and `clock() - _loaded_at < ttl_seconds`, return it. No lock, no database (Req 6.1). Reading two attributes without the lock is safe: the index is immutable, and the worst a race does is one extra reload check.
2. **Stale copy and someone is already loading?** If `_index` is set and `lock.acquire(blocking=False)` fails, return the stale copy at once rather than wait (Req 7.4).
3. **No copy at all?** Block on the lock. When the lock is released, check again: the loader has usually just filled it, so most waiters return without a query (Req 7.4).
4. **Backing off?** If `_index` is set and `clock() < _retry_at`, return the stale copy without trying (Req 7.5: not one failed query per keystroke).
5. **Load.** Call `read_model.list_searchable_stations()` and `SearchIndex.build(...)`, then set `_index` and `_loaded_at`.
   - On `ReadModelUnavailableError`, if a stale copy exists: log a warning (the first one per outage; repeats at debug, as `_Availability` does), set `_retry_at = clock() + min(retry_seconds, ttl)`, and return the stale copy (Req 7.5). With no copy, re-raise, giving the existing `503` (Req 7.6).
   - Any other exception propagates (a `500`, as anywhere else). The old copy stays for the next request.
6. A load that succeeds after an outage logs once at info that search is back.

`ttl_seconds = 0` means step 1 never holds, so every search loads (Req 7.7). The setting is `ge=0`. The time to live counts from when a load **finished**, so a slow load can't make the new index immediately stale.

The cache keeps exactly one index. It doesn't grow with the number of distinct queries (Req 7.8). The list and detail endpoints don't use it (Req 7.9).

**Built in the lifespan**, beside the read model: `app.state.station_search = CachedSearchIndex(read_model, ttl_seconds=settings.search_index_ttl_seconds)`. Building it does no I/O, so the app starts with the database down (Req 7.2). `get_station_search(request)` returns it. Unit tests override that dependency with a `CachedSearchIndex` over the fake.

**Staleness seen by a user:** worst case is the index time to live (300 s) plus the browser's `max-age` (300 s). That's ten minutes for a brand-new station, against data that arrives every 15 minutes, which is acceptable for a search box. Both numbers are settings.

---

## 7. Query parameters: `search_query.py`

```python
@dataclass(frozen=True, slots=True)
class SearchQuery:
    text: str                # normalised, original case, echoed as `query`
    terms: tuple[str, ...]   # casefolded words, at least one
    limit: int
```

The `search_query(request, q, limit)` dependency checks, in order, collecting errors so that one `422` lists them all:

| Check | Error `loc`, `type`, message |
|---|---|
| Repeated or unknown parameter (allowed: `q`, `limit`), via the moved `parameter_name_errors` | `["query", name]`, `multiple_values` / `extra_forbidden` (as feature 5) |
| `q` missing | FastAPI's own `missing` error |
| `q` contains a control character (Unicode category `Cc`, which includes NUL, tab and newline) | `["query","q"]`, `value_error`, "must not contain control characters" (Req 4.4) |
| Normalised `q` shorter than 2 characters | `string_too_short`, "must be at least 2 characters" (Req 4.1) |
| Normalised `q` longer than 100 characters | `string_too_long`, "must be at most 100 characters" (Req 4.2) |
| `q` has no letters or digits (for example `--` or `__`), so no terms | `value_error`, "must contain a letter or digit" |
| `limit` not plain digits `[0-9]+`, or outside 1 to 25 | `["query","limit"]`, `int_parsing` / `greater_than_equal` / `less_than_equal` (Req 4.3). Plain digits only, checked before Pydantic, so `1e1`, `+5`, `10.0` and ` 5` are rejected |

Tabs and newlines count as control characters and are rejected, not collapsed. A search box never sends them, and treating every `Cc` the same keeps the rule to one line. Collapsing (Req 2.2) applies to the remaining whitespace, such as ordinary and non-breaking spaces.

Errors are raised as `RequestValidationError`, so they go through feature 4's handler as `422` Problem Details with `errors` (Req 8.1). No message contains the submitted value.

---

## 8. Response schemas

```python
class StationSearchResult(ApiSchema):
    reference: str
    label: str
    town: str | None
    river_name: str | None
    location: LocationSchema | None
    measures: list[MeasureSummarySchema]
    matched_on: Literal["reference", "label", "town", "river_name"]

    @classmethod
    def from_hit(cls, hit: SearchHit) -> "StationSearchResult": ...

class StationSearchResponse(ApiSchema):
    query: str
    limit: int
    total: int
    results: list[StationSearchResult]

    @classmethod
    def from_result(cls, query: SearchQuery, result: SearchResult) -> "StationSearchResponse": ...
```

They reuse the existing `LocationSchema`, `MeasureSummarySchema` and `_location` helper, so `location` and `measures` are exactly the list's shapes (Req 5.2). The mapping names every field, as the other schemas do (Req 5.4). There's no typical range, area or region (Req 5.5).

### Example

`GET /api/v1/search/stations?q=wye&limit=2`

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
      "measures": [{"id": "T1009-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}],
      "matched_on": "label"
    },
    {
      "reference": "T1007",
      "label": "Ross-on-Wye",
      "town": "Ross-on-Wye",
      "river_name": "River Wye",
      "location": {"latitude": 51.91, "longitude": -2.59},
      "measures": [{"id": "T1007-level-stage-i-15_min-mASD", "parameter": "level", "qualifier": "Stage"}],
      "matched_on": "label"
    }
  ]
}
```

Wyebridge is tier 2 (the label starts with `wye`); Ross-on-Wye is tier 3 (a later label word does). With `limit=1`, `total` would still be 2, so the frontend can say "Showing 1 of 2".

---

## 9. The route and errors

```python
router = APIRouter(prefix="/search", tags=["search"], responses=COMMON_PROBLEM_RESPONSES)

@router.api_route("/stations", methods=READ_METHODS, response_model=StationSearchResponse,
                  responses=CACHED_RESPONSES)
def search_stations(query: SearchQueryDep, request: Request,
                    search: StationSearchDep, settings: SettingsDep) -> Response:
    result = search.current().search(query.terms, query.limit)
    body = StationSearchResponse.from_result(query, result)
    return cached_json_response(request, body, settings.cache_max_age_seconds)
```

`READ_METHODS` moves from `routes/stations.py` to a small shared spot (`routes/__init__.py`) so both routers use it. `HEAD` behaves as on the other routes.

| Case | Result | Mechanism |
|---|---|---|
| Bad `q`, `limit` or parameter names | `422` Problem Details | `search_query` dependency, existing handler (Req 8.1) |
| No copy and database down | `503` | `ReadModelUnavailableError` from `current()`, existing handler (Req 8.2) |
| Stale copy and database down | `200` from the stale copy, a warning logged | Section 6 step 5 |
| Unexpected failure | `500` | Existing middleware |
| Any error | `Cache-Control: no-store`, no `ETag`, CORS headers | Existing handlers and middleware order (Req 8.3, 8.4) |

There are no new problem types.

---

## 10. Testing strategy

| Level | File | What |
|---|---|---|
| Unit, pure | `tests/unit/views/test_search.py` | `words` on punctuation, digits, `ß`, empty; `normalise_query`; `query_terms` dedupes; every matching rule in Req 2 (each field, case, word start versus mid-word, multi-term AND across fields, reference prefix only, area/region/measures never match, wildcard characters literal); each ranking tier with a two-station fixture that proves the order; ties by label then reference, including case (`abbey` vs `Abbey`); `total` counts beyond `limit`; `limit` larger than matches; no matches; stations with no town, river, location or measures; `matched_on` for every tier |
| Unit, cache | `tests/unit/views/test_search_cache.py` | With a fake clock and a counting read model stub: first call loads; reuse while fresh (no second load); reload after the time to live; time to live counted from the end of the load; `ttl=0` loads every time; database down with no copy raises; database down with a copy returns it, logs one warning, and doesn't retry until `retry_seconds`; recovery logs once; another exception propagates and keeps the old copy; concurrency: a read model that blocks on an `Event`, eight threads, exactly one load, the others get the stale copy or the new one |
| Unit, DTO | `tests/unit/views/test_dtos.py` | `SearchableStation` validation; `StationDetail.searchable()` |
| Unit, config | `tests/unit/test_config.py` | Default 300, `0` allowed, `-1` rejected, read from `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS` |
| API, fake | `tests/unit/entrypoints/test_search_stations.py` | Through the app with the fake: a search; no results (`200`, empty); one exact JSON response pinned field for field (Req 10.3); `limit` default and bounds; every `422` in section 7, and that none echoes the input; the cache isn't touched on a `422`; `503` with no copy; `HEAD`; `ETag`, `304`, no `ETag` on errors; CORS on success and on a `422` |
| API, existing | `test_daily_readings.py` | Still passes after `parameter_name_errors` moves (unchanged messages) |
| API, OpenAPI | `test_openapi.py` | The path is listed with `200`, `304`, `422`, `503` and its two parameters |
| Integration, views | `tests/integration/views/test_read_model_agreement.py` | `list_searchable_stations()` gives the same stations from SQL and the fake, including the duplicate-reference and no-measures seeds |
| Integration, API | `tests/integration/api/test_search_api.py` | Real lifespan against the seeded database: a few searches end to end (label, river, town, reference, multi-term), and the response for one pinned against `seed_data.py` (Req 10.4) |
| Speed, manual | `scripts/search_benchmark.py` (not in CI) | Build an index from a few thousand generated stations shaped like EA names, run a few hundred typical queries, print p50/p95 of `search()`. Run on Shane's Mac against his real database for the README figure (Req 6.2) |

### Seed data

`db/seed.sql` gains four stations, ids 7 to 10. Each has one level measure, except the rain gauge.

| Ref | Label | Town | River | Case |
|---|---|---|---|---|
| T1007 | Ross-on-Wye | Ross-on-Wye | River Wye | hyphenated words; `wye ross`; label word versus label start |
| T1008 | St Mary's Bridge | NULL | NULL | apostrophe; no town or river (rain gauge, `rainfall` measure) |
| T1009 | Wyebridge | Hay | River Wye | label starts with `wye`; ranking against T1007 |
| T1010 | Kingston | Kingston upon Thames | River Thames | `upon` matches the town; `ton` matches nothing |

`seed_data.py` gains their expected DTOs. The expectations for stations T1001 to T1006 don't change. The full-list expectation (`STATIONS`, used by the list and agreement tests) grows by these four, because they're in the same database. That's the only change to existing tests, and it's a data change, not a behaviour change (Req 10.5).

---

## 11. ADR 0006: search an in-memory index, not the database

- **Context:** autocomplete sends a request per keystroke; Shane wanted to avoid a database query each time; the database belongs to the Java ingestor, so no `pg_trgm` or indexes; a few thousand stations.
- **Decision:** each API process keeps an immutable index of every station's searchable fields, loaded through the read model port, reloaded after a configurable time to live (300 s), with a single loader and stale-on-error. Matching and ranking are plain Python.
- **Consequences:** a typing user costs no database calls; new stations take up to the time to live to appear; each process holds its own copy (under 1 MB); typo tolerance can be added in Python later without a database change; if the station count grew by orders of magnitude, a database-side search would need revisiting.

---

## 12. Requirement traceability

| Req | Covered by |
|---|---|
| 1 Search stations | Sections 3, 4, 9 |
| 2 Matching rules | Section 5, section 7 (normalising) |
| 3 Ranking | Section 5 (tiers, `nsmallest`, sorted entries) |
| 4 Query parameters | Section 7 |
| 5 Response shape | Section 8 |
| 6 Speed | Sections 5 (cost), 6 step 1, benchmark in section 10 |
| 7 Search index cache | Section 6 |
| 8 Errors | Section 9 |
| 9 Read model | Section 4 (port method, SQL reuse, fake), section 2 (import-linter) |
| 10 Testing | Section 10 |
| 11 Quality and docs | Files table, section 11 |

---

## 13. Design choices (Shane, 2026-12-20, all accepted)

1. **No new SQL.** `list_searchable_stations()` reuses the station list's statement and mapping, which already reads town and river. It costs a little more than a narrower query, but only once per time to live.
2. **Search logic in `views/`.** `search.py` and `search_cache.py` sit with the read side, both framework-free, rather than in `service_layer/`. Search is a read concern, and `service_layer` is kept for commands.
3. **Stale-while-loading.** When a copy exists, requests that find it stale don't wait for the reload; they get the old copy. Only the very first search after startup waits.
4. **30-second retry back-off** after a failed reload, while serving the stale copy. It's a constructor argument, not a setting, to keep the configuration surface small.
5. **Tabs and newlines in `q` are a `422`** (control characters), not collapsed like spaces.
6. **`q` with no letters or digits is a `422`** ("must contain a letter or digit"), a small addition to Requirement 4, since such a query has no terms to match.
7. **Four new seed stations**, so the full station list expectation grows by four (section 10).
8. **A benchmark script, not a CI test**, for the 20 ms target. Timing tests in CI are flaky.
9. **ADR 0006** for the in-memory index.
