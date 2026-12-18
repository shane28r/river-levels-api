# Design: Daily Readings API

**Feature:** `daily-readings-api`
**Stage:** 2 of 3 (Design). Approved 2026-12-18.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-18 with all six draft decisions; daily maximum only (averages are a later feature)

## 1. Overview

This feature adds one route, `GET /api/v1/stations/{reference}/readings/daily`, on top of what features 3 and 4 built. The read model already computes per-measure daily maxima, and feature 4 already provides the Problem Details handlers, the `503` translation, CORS, `HEAD` and `ETag` caching. The new pieces are:

- **a pure date range module**, `entrypoints/api/date_range.py`, that applies the defaults and the limits with no FastAPI in it, so the rules are unit tested on their own
- **query parameter types** that accept only `YYYY-MM-DD` dates and a non-blank measure id
- **two dependencies**: one for "today", which tests replace, and one that turns the three query parameters into a validated `DailyReadingsQuery` or a `422`
- **response schemas** that group the daily maxima by measure, with each measure's `parameter`, `qualifier` and `unit`
- **one row in `DOMAIN_PROBLEMS`** for `MeasureNotFoundError`
- **one setting**, `daily_readings_max_days`, default 1,827

Nothing changes in the domain, the read model port, its SQL or the fake.

### Design principles

1. **Validate everything before the first query.** Parsing, defaults and limits all run in dependencies, before the route body. A bad request never reaches the read model, so its own `ValueError` checks are a safety net, not the way clients learn about mistakes (Req 3.6, 4.4).
2. **Date rules are plain Python.** `resolve_date_range` takes the two optional dates, today and the limit, and returns a range or raises. No clock, no HTTP, no settings object, so every rule is one line of a parametrised test (Req 9.1).
3. **One format for every 422.** Cross-parameter errors (order, length, overflow) are raised as FastAPI's `RequestValidationError`, so they go through feature 4's existing handler and look exactly like a single bad parameter.
4. **Routes stay thin.** The route makes two read model calls, maps the results and returns. It catches nothing (Req 7.5).
5. **Never echo the input.** Every message the feature writes is fixed text or names the limit; none contains the value the client sent (Req 3.5).

---

## 2. Components

```mermaid
graph TD
  subgraph entrypoints/api
    ROUTES[routes/stations.py<br/>+ get_daily_readings]
    QUERY[readings_query.py<br/>IsoDate, MeasureId, DailyReadingsQuery,<br/>daily_readings_query dependency]
    RANGE[date_range.py<br/>DateRange, DateRangeError, resolve_date_range]
    DEPS[dependencies.py<br/>+ get_today, TodayDep]
    SCHEMAS[schemas.py<br/>+ DailyReadingsResponse, MeasureDailyReadings, DailyMaxValue]
    PROB[problems.py<br/>+ MEASURE_NOT_FOUND]
    CACHE[caching.py<br/>cached_json_response]
  end
  CONFIG[config.py<br/>+ daily_readings_max_days]
  PORT[views/port.py<br/>StationReadModel]
  DOMAIN[domain/exceptions.py<br/>MeasureNotFoundError]

  ROUTES --> QUERY
  ROUTES --> SCHEMAS
  ROUTES --> CACHE
  ROUTES --> DEPS
  QUERY --> RANGE
  QUERY --> DEPS
  DEPS --> CONFIG
  DEPS --> PORT
  PROB --> DOMAIN
```

### Files

| File | Change |
|---|---|
| `src/river_levels/config.py` | Add `daily_readings_max_days: int = Field(default=1827, ge=365)` |
| `src/river_levels/entrypoints/api/date_range.py` | New: `DateRange`, `DateRangeError`, `resolve_date_range` and the constants (section 4) |
| `src/river_levels/entrypoints/api/readings_query.py` | New: `IsoDate`, `MeasureId`, `DailyReadingsQuery`, `daily_readings_query` (section 5) |
| `src/river_levels/entrypoints/api/dependencies.py` | Add `get_today` and `TodayDep` |
| `src/river_levels/entrypoints/api/schemas.py` | Add the three daily readings schemas (section 6) |
| `src/river_levels/entrypoints/api/problems.py` | Add `MEASURE_NOT_FOUND` and its `DOMAIN_PROBLEMS` row |
| `src/river_levels/entrypoints/api/routes/stations.py` | Add `get_daily_readings` |
| `tests/unit/entrypoints/conftest.py` | `CountingReadModel` also counts daily calls; a fixed-today override |
| `tests/unit/entrypoints/test_date_range.py` | New: the date rules, parametrised |
| `tests/unit/entrypoints/test_daily_readings.py` | New: API tests against the fake |
| `tests/unit/test_config.py` | The new setting's default and bounds |
| `tests/integration/api/test_daily_readings_api.py` | New: end-to-end against the seeded database |
| `README.md`, `.env.example` | Endpoint, examples, defaults, limit, the new setting |
| `docs/PORT_PLAN.md` | Mark feature 5 done; correct the `max_reading_per_day` wording |
| `docs/adr/0005-daily-readings-dates.md` | New ADR (section 10) |

The route goes in the existing stations router: the path is under `/stations/{reference}`, and the router already carries the prefix, tags and common problem responses. A separate `readings.py` router is worth it once raw readings arrive.

---

## 3. Request flow

```mermaid
sequenceDiagram
  participant C as Client
  participant F as FastAPI (dependencies)
  participant R as get_daily_readings
  participant RM as StationReadModel
  C->>F: GET /api/v1/stations/T1001/readings/daily?start=2026-06-01
  F->>F: parse start, end (IsoDate), measure (MeasureId)
  F->>F: resolve_date_range(start, end, today, max_days)
  alt any parameter invalid
    F-->>C: 422 problem (errors[]), read model never called
  else valid
    F->>R: DailyReadingsQuery(start, end, measure_id)
    R->>RM: get_station("T1001")
    RM-->>R: StationDetail (or StationNotFoundError -> 404)
    R->>RM: daily_max_readings("T1001", measure_id, start, end)
    RM-->>R: [DailyReading] (or MeasureNotFoundError -> 404)
    R->>R: DailyReadingsResponse.from_results(...)
    R-->>C: 200 JSON + ETag + Cache-Control (or 304)
  end
```

A request with both bad dates and an unknown station gets the `422`: validation runs first. A `ReadModelUnavailableError` from either call is the existing `503`.

### Why two read model calls

`daily_max_readings` returns `DailyReading(day, measure_id, max_value)`, without the measure's parameter or unit, and with nothing at all for a measure that has no readings in the range. Both are needed for the grouped response (Req 6.2, 6.3), and `get_station` already returns them. So the route calls `get_station` first, then `daily_max_readings`.

The cost is one extra indexed lookup by reference. The SQL read model looks the station up again inside `daily_max_readings`; that is a primary-key-sized query next to the daily aggregate. A combined port method, returning the station and its maxima from one session, would save it, but it changes the read model, which the requirements leave alone. It can come with the averages feature, which changes the port anyway.

The two calls are separate sessions. The Java ingestor only adds rows, so the one thing that can change between them is a new measure appearing. A reading for a measure the first call didn't return is left out of the response: the station's measures from `get_station` decide what is listed.

---

## 4. Date rules: `date_range.py`

No FastAPI, Pydantic or settings imports. Everything it needs is passed in.

```python
DEFAULT_RANGE_DAYS = 365
"""Length of the range when a date is left out, counting both ends (requirements Decision 3)."""

LATEST_END = date.max - timedelta(days=1)
"""The latest `end` accepted. The read model queries up to the start of the day after `end`,
which doesn't exist for 9999-12-31."""


@dataclass(frozen=True, slots=True)
class DateRange:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


class DateRangeError(ValueError):
    """A date range the endpoint can't serve. `parameter` is the query parameter to blame,
    or None when the problem is the combination. The message never contains a date the
    client sent."""

    def __init__(self, message: str, error_type: str, parameter: str | None = None) -> None: ...


def resolve_date_range(
    start: date | None, end: date | None, *, today: date, max_days: int
) -> DateRange: ...
```

### Rules, in the order they are applied

| Step | Condition | Result | Error `type`, `loc`, message |
|---|---|---|---|
| 1 | neither given | `end = today`, `start = today - 364` | |
| 2 | only `start` | `end = start + 364` | if that passes `date.max`: `date_out_of_range`, `start`, "start is too late to work out a default end; give end as well" |
| 3 | only `end` | `start = end - 364` | if that is before `date.min`: `date_out_of_range`, `end`, "end is too early to work out a default start; give start as well" |
| 4 | both given | as given | |
| 5 | `end > LATEST_END` | error | `date_out_of_range`, `end`, "end must be on or before 9999-12-30" |
| 6 | `start > end` | error | `date_range_order`, whole query, "start must be on or before end" |
| 7 | `days > max_days` | error | `date_range_too_long`, whole query, "The range from start to end must be at most {max_days} days" |

Steps 2 and 3 catch `OverflowError` from the `timedelta` arithmetic and raise `DateRangeError` from it. Step 5 is Req 3.4 applied to a given `end` too: `end=9999-12-31` would otherwise overflow in the read model and be a `500`. "364" is written as `DEFAULT_RANGE_DAYS - 1`, never as a literal.

Range length counts both ends, so a range of exactly `max_days` passes and `max_days + 1` fails (Req 4.5). With the defaults, the default range (365) always fits, because the setting can't be below 365.

---

## 5. Query parameters: `readings_query.py`

### Parsing one parameter

Pydantic's lax `date` accepts more than `YYYY-MM-DD`. Checked against the installed versions (FastAPI 0.168, Pydantic 2.14): `2026-12-01T00:00:00` is accepted as a date, and `1733011200` is accepted as a Unix timestamp. Both break Req 3.1. So the parameter types check the text first:

```python
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # [0-9], not \d: \d matches any Unicode digit

def _require_iso_date_text(value: object) -> object:
    if isinstance(value, str) and _ISO_DATE.fullmatch(value) is None:
        raise ValueError("must be a date in YYYY-MM-DD format")
    return value

IsoDate = Annotated[date, BeforeValidator(_require_iso_date_text)]
```

The text check runs first and Pydantic's own `date` parsing second, so `2026-13-01` and `2026-02-30` get Pydantic's message ("month value is outside expected range of 1-12"), which names no input. Either way the `422` handler sends `loc`, `msg` and `type` only, never `input`.

```python
def _require_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value  # unchanged: the id is matched exactly, as given

MeasureId = Annotated[str, AfterValidator(_require_non_blank)]
```

`measure` also gets `Query(max_length=255)`: EA measure ids are about 40 characters, and there is no reason to pass a megabyte of text to the database.

### The dependency

```python
@dataclass(frozen=True, slots=True)
class DailyReadingsQuery:
    start: date
    end: date
    measure_id: str | None


def daily_readings_query(
    settings: SettingsDep,
    today: TodayDep,
    start: Annotated[IsoDate | None, Query(description=...)] = None,
    end: Annotated[IsoDate | None, Query(description=...)] = None,
    measure: Annotated[MeasureId | None, Query(max_length=255, description=...)] = None,
) -> DailyReadingsQuery:
    try:
        date_range = resolve_date_range(
            start, end, today=today, max_days=settings.daily_readings_max_days
        )
    except DateRangeError as error:
        loc = ("query", error.parameter) if error.parameter else ("query",)
        raise RequestValidationError(
            [{"loc": loc, "msg": str(error), "type": error.error_type}]
        ) from error
    return DailyReadingsQuery(date_range.start, date_range.end, measure)


DailyReadingsQueryDep = Annotated[DailyReadingsQuery, Depends(daily_readings_query)]
```

Raising `RequestValidationError` with a hand-built error list was checked against FastAPI 0.168: the existing handler turns it into the same `422` shape as a Pydantic error, with `errors[0].loc == ["query", "start"]` (or `["query"]` for the whole query). Cross-parameter errors are found only once both parameters parse, so a request with one unparseable date reports just that.

### "Today"

```python
def get_today() -> date:
    """The current UTC date. Tests override this dependency with a fixed date."""
    return datetime.now(UTC).date()

TodayDep = Annotated[date, Depends(get_today)]
```

FastAPI resolves it once per request, so the default range can't straddle midnight between two calls.

---

## 6. Response schemas

Added to `schemas.py`, on `ApiSchema` (extra fields forbidden, frozen), with every field required:

```python
class DailyMaxValue(ApiSchema):
    date: datetime.date   # the field is called date, so the type is written datetime.date
    max_value: float

class MeasureDailyReadings(ApiSchema):
    id: str
    parameter: str
    qualifier: str | None
    unit: str | None
    readings: tuple[DailyMaxValue, ...]

class DailyReadingsResponse(ApiSchema):
    reference: str
    start: datetime.date
    end: datetime.date
    measures: tuple[MeasureDailyReadings, ...]

    @classmethod
    def from_results(
        cls,
        station: StationDetail,
        readings: Sequence[DailyReading],
        *,
        start: datetime.date,
        end: datetime.date,
        measure_id: str | None,
    ) -> "DailyReadingsResponse": ...
```

`schemas.py` imports the `datetime` module and writes `datetime.date`, because a Pydantic field named `date` whose type is also spelled `date` clashes with it.

`from_results` builds a `dict[str, list[DailyMaxValue]]` from `readings` (which arrive ordered by day), then walks `station.measures` in order, keeping only `measure_id` when it is set, and emits each measure with its list, empty when it has none (Req 6.3). It names every field, like the station `from_dto` methods (Req 6.7).

### Example

`GET /api/v1/stations/T1001/readings/daily?start=2026-12-01&end=2026-12-02`

```json
{
  "reference": "T1001",
  "start": "2026-12-01",
  "end": "2026-12-02",
  "measures": [
    {
      "id": "T1001-flow--i-15_min-m3_s",
      "parameter": "flow",
      "qualifier": null,
      "unit": "m3/s",
      "readings": [{"date": "2026-12-01", "max_value": 12.5}]
    },
    {
      "id": "T1001-level-stage-i-15_min-mASD",
      "parameter": "level",
      "qualifier": "Stage",
      "unit": "mASD",
      "readings": [
        {"date": "2026-12-01", "max_value": 0.9},
        {"date": "2026-12-02", "max_value": 0.4}
      ]
    }
  ]
}
```

The final example values come from `tests/integration/views/seed_data.py`; the ids above are illustrative and the OpenAPI example will use the real seed ids, as `schemas.py` does for stations.

---

## 7. The route

```python
@router.api_route(
    "/{reference}/readings/daily",
    methods=READ_METHODS,
    response_model=DailyReadingsResponse,
    responses={
        **CACHED_RESPONSES,
        404: problem_response_doc("No station has this reference, or it has no such measure"),
    },
)
def get_daily_readings(
    reference: str,
    query: DailyReadingsQueryDep,
    request: Request,
    read_model: StationReadModelDep,
    settings: SettingsDep,
) -> Response:
    """The highest value of each measure on each UTC day from start to end, inclusive. ..."""
    station = read_model.get_station(reference)
    readings = read_model.daily_max_readings(reference, query.measure_id, query.start, query.end)
    body = DailyReadingsResponse.from_results(station, query, readings)
    return cached_json_response(request, body, settings.cache_max_age_seconds)
```

The `422` entry is added by FastAPI for the query parameters and rewritten to Problem Details by `_document_problems`, as for every route. The docstring and the `Query(description=...)` texts carry the defaults and the limit into the OpenAPI document.

`HEAD`, CORS and the `ETag` come from feature 4's pieces without change. When no dates are given the `ETag` changes at midnight UTC, because the echoed `start` and `end` do; that is correct.

---

## 8. Errors

| Case | Status | `type` | Where |
|---|---|---|---|
| Unparseable date, datetime, Unix number, blank or overlong `measure` | 422 | `/problems/validation-error` | Pydantic, via the existing handler |
| `start` after `end`, range over the limit, date overflow | 422 | `/problems/validation-error` | `daily_readings_query` raises `RequestValidationError` |
| Unknown station | 404 | `/problems/station-not-found` | existing `DOMAIN_PROBLEMS` row |
| Station has no such measure | 404 | `/problems/measure-not-found` (**new**) | new `DOMAIN_PROBLEMS` row |
| Database unreachable | 503 | `/problems/service-unavailable` | existing |
| Anything else | 500 | `about:blank` | existing middleware |

```python
MEASURE_NOT_FOUND = ProblemType("/problems/measure-not-found", "Measure not found", 404)
DOMAIN_PROBLEMS = {StationNotFoundError: STATION_NOT_FOUND, MeasureNotFoundError: MEASURE_NOT_FOUND}
```

`detail` is the exception's message, "Station 'T1001' has no measure 'X'", as Req 5.4 asks. That names the client's measure id in a `404`, the same as the station `404` names the reference; the no-echo rule (Req 3.5) is about `422` messages.

Every `422` message the feature writes:

| `type` | `msg` |
|---|---|
| `value_error` | "Value error, must be a date in YYYY-MM-DD format" |
| `value_error` | "Value error, must not be blank" |
| `date_out_of_range` | "start is too late to work out a default end; give end as well" (and the `end` twin) |
| `date_out_of_range` | "end must be on or before 9999-12-30" |
| `date_range_order` | "start must be on or before end" |
| `date_range_too_long` | "The range from start to end must be at most 1827 days" |

---

## 9. Testing strategy

| Level | File | What |
|---|---|---|
| Unit, pure | `test_date_range.py` | Parametrised over (start, end, today) → expected range: all four given/missing combinations; leap years (`2024-02-29` plus 364); `max_days` exactly and plus one; start after end; overflow at both ends; `end = 9999-12-31` and `9999-12-30`; `DateRange.days`; each error's `type`, `parameter` and that its message contains no ISO date from the input |
| Unit, config | `test_config.py` | Default 1827; 365 accepted; 364 and 0 rejected; read from `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS` |
| API, fake | `test_daily_readings.py` | Every case in Req 9.2: all measures, one measure, unknown station, unknown measure, blank measure, no measures, a measure with no readings, each bad date form (`2026-1-01`, `2026-13-01`, `2026-12-01T00:00:00`, `1733011200`, `yesterday`), start after end, over the limit, `503`, `HEAD`. One test pins a whole response field for field. A test asserts no `422` body contains the rejected text. A test asserts the read model is not called for any `422` (the counting fake). The defaults are tested with `get_today` overridden to a fixed date |
| API, caching * | `test_daily_readings.py` | `ETag` present, `304` on match, no `ETag` on a `404` or `422` |
| API, OpenAPI * | `test_openapi.py` | The path is listed with `200`, `404`, `422` as Problem Details, and its three query parameters |
| Integration | `tests/integration/api/test_daily_readings_api.py` | Real lifespan against the seeded PostgreSQL: the seed station's response matches `DAILY_MAXIMA` grouped by measure; one measure; unknown measure `404`. Explicit dates, so no clock override |

The fake needs no change: it already implements `daily_max_readings` with the same checks as the SQL. `CountingReadModel` gains a `daily_calls` counter.

---

## 10. ADR 0005: daily readings take UTC dates

Recorded because it is a contract decision that differs from the Java API and isn't obvious from the code:

- **Context:** Java took ISO instants; the values are per UTC day; the read model takes dates.
- **Decision:** `YYYY-MM-DD` only, inclusive, UTC days; 365-day default counting both ends; configurable limit, default 1,827 days; strict parsing because Pydantic's lax `date` accepts timestamps.
- **Consequences:** the frontend sends dates, not instants; a user outside UTC sees UTC days (a later time zone parameter could change that); averages later add a `statistic` parameter without changing this contract.

---

## 11. Requirement traceability

| Req | Covered by |
|---|---|
| 1 Daily maxima | Sections 3, 6, 7 |
| 2 Defaults | Section 4 steps 1 to 4, `get_today` |
| 3 Date validation | Section 5 (`IsoDate`), section 4 steps 2, 3, 5, 6 |
| 4 Maximum range | Setting (section 2), section 4 step 7 |
| 5 Choosing a measure | `MeasureId`, `MEASURE_NOT_FOUND`, `from_results` filter |
| 6 Grouped response | Section 6 |
| 7 Errors | Section 8 |
| 8 HTTP behaviour | Section 7 (feature 4 pieces) |
| 9 Testing | Section 9 |
| 10 Quality and docs | Files table, section 10 |

---

## 12. Design choices for Shane to confirm

1. **Two read model calls** (`get_station`, then `daily_max_readings`) rather than a new combined port method. Keeps the read model untouched, as the requirements say; costs one small extra query. The combined method can come with averages.
2. **Cross-parameter errors use `loc: ["query"]`** with a message naming the parameters, rather than pinning them on `start` or `end` arbitrarily.
3. **Reject `end = 9999-12-31`** with a `422` (Req 3.4 extended to a given `end`), because the read model would overflow on it.
4. **`measure` capped at 255 characters.**
5. **The route lives in `routes/stations.py`**, not a new router, until raw readings arrive.
6. **ADR 0005** for the date contract.

---

## 13. Changes after code review (2026-12-18)

The review is not in the repo; these are the changes it led to, all in the feature commit.

- **Repeated and unknown query parameters are a `422`.** FastAPI takes the last copy of a repeated parameter, so `?start=bad&start=2026-12-01` was a `200`, and it ignores unknown names, so a misspelt `strat` silently gave the default range. `daily_readings_query` now checks `request.query_params` first: `type` `multiple_values` ("must be given at most once") or `extra_forbidden`, `loc ["query", name]`, one error per name, no value repeated.
- **A NUL byte in a reference is a `404`.** PostgreSQL text can't hold NUL, and psycopg raised `DataError` (a `500`). `SqlStationReadModel` treats such a reference as not found without a query; this also covers `GET /api/v1/stations/{reference}`.
- **`from_results` takes `start`, `end` and `measure_id`**, not a `DailyReadingsQuery`, so `schemas.py` no longer imports the request-dependency module.
- **A default `end` past `9999-12-30` blames `start`** ("start is too late to work out a default end"), since the client didn't send `end`.
- **The default limit in the OpenAPI text comes from `Settings`**, not a literal.
- **"Now" is a dependency**, `get_now`, and `get_today` derives from it. With no dates, `max-age` is the smaller of the setting and `seconds_until_next_utc_day(now)`, so a cache can't serve yesterday's default range after midnight UTC. `DailyReadingsQuery.relative_to_today` marks that case.
- **The end-to-end tests compare against literal JSON** written from the seed, not against `from_results`.
- Not changed: the route still makes two read model calls (section 3); a combined port method can come with the averages feature.

