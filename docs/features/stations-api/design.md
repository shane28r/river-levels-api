# Design: Stations API

**Feature:** `stations-api`
**Stage:** 2 of 3 (Design). Approved 2026-12-18.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-18 with all six draft choices

## 1. Overview

This feature adds the first `/api/v1` endpoints and the HTTP plumbing that every later endpoint shares:

- **two routes**, `GET /api/v1/stations` and `GET /api/v1/stations/{reference}`, in `entrypoints/api/routes/stations.py`
- **response schemas** for stations and measures, mapped field by field from the read model DTOs
- **Problem Details**: one module that turns every error (domain exceptions, unknown paths, wrong methods, validation errors, an unreachable database, unexpected exceptions) into an RFC 9457 response
- **wiring**: the lifespan builds one `SqlStationReadModel`, and routes get it through a dependency typed as the `StationReadModel` port
- **one new read model exception**, `ReadModelUnavailableError`, so the API can answer `503` without importing SQLAlchemy
- **HTTP caching** (optional *): a strong `ETag`, `304 Not Modified` and `Cache-Control`

### Design principles

1. **Routes are thin.** A route calls the read model once, maps the DTO onto its schema, and returns it. No `try`/`except` in routes: errors go to the handlers (Req 3.4).
2. **The contract is explicit.** Each schema has a `from_dto` that names every field, so adding a DTO field never leaks into a response (Req 5.2). Schemas forbid extra fields and are frozen (Req 5.6).
3. **One place for errors.** Every error status, `type` and title is defined in one table in `problems.py`. Feature 5 adds a row for `MeasureNotFoundError` and nothing else.
4. **No SQLAlchemy in the entrypoints.** The read model translates "can't reach the database" into its own exception. Import-linter's rules stay as they are (Req 6.6).
5. **Nothing kept between requests.** Every request reads fresh data, and the `ETag` is computed from it (Req 1.7, 8.5).

---

## 2. Components

```mermaid
graph TD
  subgraph entrypoints/api
    APP[app.py<br/>create_app, lifespan, middleware]
    DEPS[dependencies.py<br/>get_station_read_model]
    ROUTES[routes/stations.py<br/>list_stations, get_station]
    SCHEMAS[schemas.py<br/>StationListResponse, StationResponse, ...]
    PROB[problems.py<br/>ProblemDetail, handlers, UnhandledErrorMiddleware]
    CACHE[caching.py *<br/>cached_json_response]
  end
  subgraph views
    PORT[port.py<br/>StationReadModel, ReadModelUnavailableError]
    SQL[sql.py<br/>SqlStationReadModel]
  end
  DOMAIN[domain/exceptions.py<br/>DomainError, StationNotFoundError]
  FAKE[tests/fakes.py<br/>FakeStationReadModel]

  APP --> ROUTES
  APP --> PROB
  APP -->|builds in lifespan| SQL
  ROUTES --> DEPS
  ROUTES --> SCHEMAS
  ROUTES --> CACHE
  DEPS --> PORT
  PROB --> DOMAIN
  PROB --> PORT
  SQL -.implements.-> PORT
  FAKE -.implements.-> PORT
```

### Files

| File | Change |
|---|---|
| `src/river_levels/views/port.py` | Add `ReadModelUnavailableError` |
| `src/river_levels/views/sql.py` | Translate connection failures into `ReadModelUnavailableError`, and log them |
| `src/river_levels/views/__init__.py` | Export `ReadModelUnavailableError` |
| `src/river_levels/config.py` | Add `cache_max_age_seconds` (*) |
| `src/river_levels/entrypoints/api/app.py` | Build the read model in the lifespan; install problem handlers and middleware; include the stations router; expose `ETag` in CORS (*) |
| `src/river_levels/entrypoints/api/dependencies.py` | New: `get_station_read_model` |
| `src/river_levels/entrypoints/api/problems.py` | New: `ProblemDetail` schema, the problem table, exception handlers, `UnhandledErrorMiddleware` |
| `src/river_levels/entrypoints/api/schemas.py` | Add the station and measure schemas |
| `src/river_levels/entrypoints/api/routes/stations.py` | New: the two routes |
| `src/river_levels/entrypoints/api/caching.py` | New (*): `ETag`, `If-None-Match`, `Cache-Control` |
| `tests/unit/entrypoints/...` | API tests against the fake (section 8) |
| `tests/integration/api/test_stations_api.py` | End-to-end tests against the seeded database |
| `README.md` | Endpoints, examples, Java path mapping |
| `docs/adr/0004-problem-details.md` | New ADR (section 9) |

`health.py` is unchanged. `get_database_check` stays where it is, since only `health.py` uses it.

---

## 3. Request flow

```mermaid
sequenceDiagram
  participant C as Client (browser)
  participant CORS as CORSMiddleware
  participant U as UnhandledErrorMiddleware
  participant H as Exception handlers
  participant R as Route
  participant RM as StationReadModel
  C->>CORS: GET /api/v1/stations/T1001
  CORS->>U: request
  U->>H: request
  H->>R: get_station("T1001")
  R->>RM: get_station("T1001")
  alt found
    RM-->>R: StationDetail
    R-->>C: 200 StationResponse (+ ETag, Cache-Control *)
  else StationNotFoundError
    RM-->>H: raises
    H-->>C: 404 application/problem+json
  else ReadModelUnavailableError
    RM-->>H: raises
    H-->>C: 503 application/problem+json
  else any other exception
    RM-->>U: raises
    U-->>C: 500 application/problem+json
  end
  Note over CORS,C: CORS headers are added to every one of these responses
```

### Middleware order

Starlette sends an exception with no handler to `ServerErrorMiddleware`, which sits **outside** `CORSMiddleware`. A `500` built there would carry no `Access-Control-Allow-Origin`, and the browser would hide it from the frontend as a CORS failure (Req 7.1). So `500`s come from our own small middleware, added **inside** CORS:

```
ServerErrorMiddleware (Starlette, never reached now)
  CORSMiddleware            <- added last, so outermost of ours
    UnhandledErrorMiddleware <- added first
      ExceptionMiddleware   (FastAPI: 404, 405, 422, domain and 503 handlers)
        router
```

`UnhandledErrorMiddleware` is a plain ASGI middleware (not `BaseHTTPMiddleware`, which has known problems with streaming and context variables). It wraps `send` to record whether the response has started. If an exception arrives before the response started, it logs it with `logger.exception` and sends the `500` problem. If the response had already started, it re-raises, because a second response can't be sent.

---

## 4. Read model change: `ReadModelUnavailableError`

The entrypoints can't import SQLAlchemy (import-linter), so they can't catch `OperationalError`. The read model port gets an exception of its own:

```python
# views/port.py
class ReadModelUnavailableError(Exception):
    """The read model's data store can't be reached right now. Retrying later may work.

    The message is fixed and generic: it never carries the host, user, password or driver text.
    """

    def __init__(self) -> None:
        super().__init__("The station data store is unavailable")
```

It is not a `DomainError`: an unreachable database says nothing about stations. It lives in `port.py` because it is part of the port's contract, and the port's docstrings say which methods raise it (all three).

`SqlStationReadModel` translates errors in one context manager, on a small `_Availability` object it owns, used by all three methods:

```python
# views/sql.py
class _Availability:
    @contextmanager
    def translate(self) -> Iterator[None]:
        try:
            yield
        except (OperationalError, InterfaceError, PoolTimeoutError) as error:
            level = logging.DEBUG if self._down else logging.WARNING
            self._down = True
            logger.log(level, "Station read model unavailable: %s: %s", type(error).__name__, _summary(error))
            raise ReadModelUnavailableError from error
        if self._down:
            self._down = False
            logger.info("Station read model available again")
```

- **`OperationalError`** covers refused connections, timeouts, a server shutting down and a dropped connection. **`InterfaceError`** covers a connection the driver has already closed. **SQLAlchemy's pool `TimeoutError`** covers every pooled connection staying busy for the whole pool timeout (30 s by default): FastAPI runs up to 40 sync routes at once against a default pool of 15 connections, so a slow database under load reaches it, and it is as temporary as an outage.
- **Everything else** (`ProgrammingError` for a changed schema, `DataError`, bugs) is left alone, so it becomes a `500` and is logged with its traceback. Those are faults to fix, not outages to wait out.
- **Logging:** the warning holds the driver's message on one line, which names the host but never the password, as `adapters.database` already does. Only the first failure of an outage is a warning; repeats are debug, and the first success afterwards logs at info that the store is back, so an outage doesn't log a warning per request. `_summary` is a short copy of the adapter's helper, because `views` and `adapters` are independent layers in the import-linter contract and must not import each other. The `503` handler does not log again.
- `daily_max_readings` is wrapped too, so feature 5 gets the same behaviour for free.
- The fake doesn't raise it on its own. Tests that need a `503` use a small failing stub (section 8).

---

## 5. Response schemas

All in `entrypoints/api/schemas.py`, next to the health schemas. A shared base:

```python
class ApiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
```

| Schema | Fields | Built from |
|---|---|---|
| `LocationSchema` | `latitude: float`, `longitude: float` | `domain.Location` |
| `TypicalRangeSchema` | `low: float`, `high: float` | `domain.TypicalRange` |
| `MeasureSummarySchema` | `id: str`, `parameter: str`, `qualifier: str \| None` | `views.MeasureSummary` |
| `StationSummarySchema` | `reference`, `label`, `location: LocationSchema \| None`, `measures: list[MeasureSummarySchema]` | `views.StationSummary` |
| `StationListResponse` | `stations: list[StationSummarySchema]` | `Sequence[StationSummary]` |
| `MeasureSchema` | `id`, `parameter`, `qualifier`, `datum_type`, `period_seconds: int \| None`, `unit`, `value_type` | `domain.Measure` |
| `StationResponse` | `reference`, `label`, `town`, `river_name`, `ea_area`, `ea_region`, `location`, `typical_range: TypicalRangeSchema \| None`, `measures: list[MeasureSchema]` | `views.StationDetail` |

- **Every field is required in the schema**, including the nullable ones (`qualifier: str | None` with no default). A schema can then never be built with a field forgotten, and every field is always in the JSON with `null` when missing (Req 5.4). FastAPI's `response_model_exclude_none` is not used.
- **`from_dto` classmethods** name every field. For example:

  ```python
  class StationSummarySchema(ApiSchema):
      ...
      @classmethod
      def from_dto(cls, station: StationSummary) -> "StationSummarySchema":
          return cls(
              reference=station.reference,
              label=station.label,
              location=LocationSchema.from_domain(station.location) if station.location else None,
              measures=[MeasureSummarySchema.from_dto(m) for m in station.measures],
          )
  ```

- **Lists, not tuples**, in the schemas, so OpenAPI shows plain arrays.
- **snake_case** names with no aliases (Decision 1). The JSON names are the Python names.
- **Example values** go in `json_schema_extra`, taken from seed station T1001, so `/docs` shows a realistic response.
- **Why not `from_attributes`?** Pydantic could read the DTOs directly, but then a new DTO field with a matching name would appear in the response silently. Explicit mapping costs a few lines and keeps Req 5.2 true by construction.

---

## 6. Routes and wiring

### Dependency

```python
# entrypoints/api/dependencies.py
def get_station_read_model(request: Request) -> StationReadModel:
    """The app's read model, built in the lifespan. Tests override this with the fake."""
    read_model: StationReadModel = request.app.state.station_read_model
    return read_model

StationReadModelDep = Annotated[StationReadModel, Depends(get_station_read_model)]
```

`get_app_settings` and `SettingsDep` in the same module give routes the app's `Settings` (stored on `app.state` by `create_app`), for the cache max-age.

### Lifespan

```python
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_engine_from_settings(settings)
    try:
        session_factory = make_session_factory(engine)
        app.state.session_factory = session_factory
        app.state.database_check = make_database_check(engine)
        app.state.station_read_model = SqlStationReadModel(session_factory)
        yield
    finally:
        engine.dispose()
```

Building the read model opens no connection, so the app still starts with the database down (Req 6.4).

### Routes

```python
# entrypoints/api/routes/stations.py
router = APIRouter(prefix="/stations", tags=["stations"], responses=COMMON_PROBLEM_RESPONSES)

@router.get("", response_model=StationListResponse)
def list_stations(read_model: StationReadModelDep) -> StationListResponse:
    """Every station, ordered by reference, with its location and a short list of its measures."""
    return StationListResponse.from_dtos(read_model.list_stations())

@router.get("/{reference}", response_model=StationResponse,
            responses={404: problem_response_doc("No station has this reference")})
def get_station(reference: str, read_model: StationReadModelDep) -> StationResponse:
    """One station in full: details, typical range and every measure."""
    return StationResponse.from_dto(read_model.get_station(reference))
```

`app.py` includes it with `prefix="/api/v1"`, so later routers (`daily readings`) join the same prefix.

- **Plain `def`**, so FastAPI runs the blocking read model in its thread pool (Req 6.5).
- **The reference** is taken as Starlette decodes it, once, with no trimming or case change (Req 2.7, 2.8). A blank reference such as `%20` reaches the read model and gets a `404`. An encoded slash (`%2F`) is decoded before routing, so it matches no route and gets the plain `404`; EA references never contain one.
- **`/api/v1/stations/`** (trailing slash) is a plain `404` problem: the app is built with `redirect_slashes=False`. FastAPI's usual `307` carries an absolute `Location` that can point at `http://` behind a TLS-terminating proxy.
- **`HEAD`** is answered on both routes, as RFC 9110 requires of a server that answers `GET`: the routes are declared with `api_route(..., methods=["GET", "HEAD"])`, and the server leaves the body out, so status and headers (`ETag`, `Content-Length`, a `404` or `503` problem's headers) match the `GET`. `HEAD` is added to the CORS methods, and a `405` lists `Allow: GET, HEAD`. The OpenAPI hook drops the `HEAD` operations (they would only repeat the `GET`) and still reports any other duplicate operation id.
- **Caching in OpenAPI** (*): `CACHED_RESPONSES` in `caching.py` documents the `ETag` and `Cache-Control` headers on the `200` and adds the `304`.

---

## 7. Problem Details

### Schema

```python
class ProblemDetail(BaseModel):
    """An RFC 9457 problem. Extension members, such as `errors`, are allowed."""
    model_config = ConfigDict(extra="allow", frozen=True)

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
```

Responses are a `JSONResponse` subclass with `media_type = "application/problem+json"` and `Cache-Control: no-store` (Req 8.4).

### The problem table

| Cause | Status | `type` | `title` | `detail` |
|---|---|---|---|---|
| `StationNotFoundError` | 404 | `/problems/station-not-found` | Station not found | `No station with reference 'X'` (the exception's message) |
| `ReadModelUnavailableError` | 503 | `/problems/service-unavailable` | Service unavailable | `Station data is temporarily unavailable. Try again later.` |
| `RequestValidationError` | 422 | `/problems/validation-error` | Request validation failed | `The request has N invalid value(s)`, with `errors: [{loc, msg, type}]` |
| `HTTPException` (no route, 405, others) | its status | `about:blank` | the HTTP reason phrase | the exception's `detail` (Starlette's "Not Found", "Method Not Allowed") |
| any other `DomainError` | 500 | `about:blank` | Internal Server Error | `An unexpected error occurred.` (logged with traceback) |
| any other exception | 500 | `about:blank` | Internal Server Error | `An unexpected error occurred.` (logged with traceback, by the middleware) |

- **`type` values** are relative URIs (Decision 3). RFC 9457 allows that; a client resolves them against the request URL. No pages are served for them yet. They are module constants, so tests and feature 5 refer to them by name.
- **Domain errors map through a dict** `{StationNotFoundError: ProblemType(...)}` read by one handler registered for `DomainError`. It walks the exception's class hierarchy (`type(exc).__mro__`), so a subclass maps like its parent. Feature 5 adds `MeasureNotFoundError` as one entry. An unmapped `DomainError` (such as `InvalidDomainValueError` escaping a DTO) is a bug, so it is a `500`.
- **422 `errors`** hold `loc`, `msg` and `type` from Pydantic, not `input` or `ctx`, so a client's input is never echoed back.
- **`instance`** is the request path, without the query string, percent-encoded again (`request_instance`), because Starlette decodes it and RFC 9457 needs a URI reference. The same encoded path goes into log lines, so a `%0A` in a URL can't forge a log line.
- **A non-standard status** on an `HTTPException` (such as `499`) keeps its code, with the title `Error`.
- **A `503`** also sends `Retry-After: 30`, a hint that costs nothing.
- **Handlers apply to the whole app**, not only `/api/v1`: an unknown path such as `/nope` gets a problem too. That is a superset of Req 4.2. `/health/ready` builds its own `503` response directly rather than raising, so it is untouched (Req 4.8).
- **OpenAPI**: `ProblemDetail` is added to the components, and `COMMON_PROBLEM_RESPONSES` (`500`, `503`) plus the per-route `404` reference it with the `application/problem+json` media type. FastAPI's default `422` entry is replaced with the problem schema on routes that have parameters (Req 4.9).

```python
def install_problem_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(ReadModelUnavailableError, _unavailable)
```

Handlers are registered for `StarletteHTTPException`, not FastAPI's subclass, so the router's own `404` and `405` are caught too.

---

## 8. HTTP caching (optional *)

```python
# entrypoints/api/caching.py
def cached_json_response(request: Request, body: BaseModel, max_age_seconds: int) -> Response:
    content = body.model_dump_json().encode()
    etag = f'"{hashlib.sha256(content).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={max_age_seconds}"}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content, media_type="application/json", headers=headers)
```

- **Strong `ETag`**: the SHA-256 of the exact body bytes. Same data, same bytes, same tag, because the read model's order is fixed (by reference, then measure).
- **`If-None-Match`** is parsed as a comma-separated list. `*` matches. Weak tags (`W/"..."`) are compared by their value, as RFC 9110 says for `If-None-Match`.
- **`304`** carries `ETag` and `Cache-Control` and no body.
- **The routes change** to take `request` and `settings` and return `cached_json_response(...)`. They keep `response_model=` so OpenAPI still documents the body; FastAPI skips validating a returned `Response`, and the schema was built and validated by `from_dto` anyway.
- **Settings:** `cache_max_age_seconds: int = Field(default=300, ge=0)`, from `RIVER_LEVELS_CACHE_MAX_AGE_SECONDS`.
- **CORS:** `expose_headers=["ETag"]` is added to `CORSMiddleware`. `allow_headers=["*"]` already lets the browser send `If-None-Match`.
- **The full list is still read on each request.** The `304` saves the transfer, not the query. With a few thousand stations that is one indexed query; a database-side change marker can come later if the numbers call for it.

If this task is skipped, the routes return their schema directly and nothing else changes.

---

## 9. Error handling summary

| Situation | Response | Logged |
|---|---|---|
| Unknown station | 404 problem, `station-not-found` | No (a normal answer) |
| Unknown path, wrong method | 404 / 405 problem, `about:blank` | No |
| Bad parameter (feature 5) | 422 problem, `validation-error`, with `errors` | No |
| Database refused, timed out or dropped, or connection pool exhausted | 503 problem, `Retry-After: 30` | Warning for the first failure of an outage, then debug; info when it recovers. Driver message on one line, no password |
| Schema mismatch, bad SQL, bug | 500 problem, generic detail | Error with traceback |
| Invalid row in the database | Not an error: the read model skips or blanks it (feature 3) | Warning, by the read model |

**ADR 0004, Problem Details for errors:** records RFC 9457 over FastAPI's default `{"detail": ...}`, relative `type` URIs, `503` for an unreachable database, and why `500`s come from a middleware inside CORS. Added to the ADR index.

---

## 10. Testing strategy

### Unit and API tests (no database, `make test`)

A new `tests/unit/entrypoints/conftest.py`:

- `fake_read_model`: `FakeStationReadModel(stations=STATIONS)` from `tests.integration.views.seed_data`, the same hand-written expectations the SQL tests use, so the fake API tests and the end-to-end tests check the same data.
- `api_app` and `api_client`: `create_app(settings)` with `get_station_read_model` overridden to return the fake. The shared `settings` fixture already points at a closed port.
- `FailingReadModel(error)`: a tiny `StationReadModel` stub that raises the given exception from every method, for the `503` and `500` cases.

| Test file | Covers |
|---|---|
| `test_stations_list.py` | Full list in reference order; exact JSON of T1001's entry; T1003's `location: null`; T1006's `measures: []`; empty list; `{"stations": [...]}` wrapper; one read model call per request (Req 1) |
| `test_station_detail.py` | Exact JSON of T1001, every field; T1002's `typical_range: null`; nulls for missing text; reference passed through unchanged (case, a percent-encoded space); unknown reference is a 404 problem naming it (Req 2, 3) |
| `test_problems.py` | Unknown path 404, `POST` 405, 422 through a test-only route with an `int` parameter (no `input` echoed), `ReadModelUnavailableError` 503 with `Retry-After` and no host or password, `RuntimeError` 500 logged with traceback, unmapped `DomainError` 500, media type, `instance`, `Cache-Control: no-store`; `/health/ready` unchanged (Req 4) |
| `test_problems.py` (real wiring) | With no override, the shared `client` (closed port) gets a 503 problem from `GET /api/v1/stations` through the real `SqlStationReadModel`, with no `127.0.0.1` or password in the body. Proves the translation end to end without PostgreSQL |
| `test_cors.py` | Allowed origin gets `Access-Control-Allow-Origin` on 200, 404, 503 and 500; refused origin gets none; preflight for `GET`; `ETag` exposed (*) (Req 7) |
| `test_caching.py` * | `ETag` present and stable; changes when the data changes; `304` on a match, `*` and a weak match; `200` on a mismatch; `Cache-Control` from settings; no `ETag` on errors (Req 8) |
| `test_head.py` | `HEAD` has the status and headers of `GET` and no body, for the list, a station and an unknown station; `304` on a match; `503` with the database down; one read model call |
| `test_openapi.py` * | Both paths listed; `200` schemas; `404`, `500`, `503` reference `ProblemDetail` as `application/problem+json` (Req 9.5) |
| `tests/unit/views/test_sql.py` (extend) | `SqlStationReadModel` over a closed port raises `ReadModelUnavailableError` from all three methods, with a generic message and the cause chained; the warning has no password |
| `tests/unit/test_config.py` (extend, *) | `cache_max_age_seconds` default, override, and rejection of a negative value |

Log assertions use pytest's `caplog`.

### End-to-end (`integration` marker, `make test-integration`)

`tests/integration/api/test_stations_api.py` builds `create_app(test_settings)` with **no override**, so the real lifespan, `SqlStationReadModel` and read-only sessions run against the seeded throwaway database:

- `GET /api/v1/stations` equals the schema mapping of `seed_data.STATIONS`' summaries, as JSON.
- `GET /api/v1/stations/T1001` equals `StationResponse.from_dto(T1001)` as JSON; `GET /api/v1/stations/NOPE` is a 404 problem.

Comparing against `from_dto` of the shared expectations keeps one source of truth, while the unit tests pin the literal JSON.

### Coverage and gates

`make check` keeps the 90% overall and 100% domain gates. No new import-linter contract is needed: the entrypoints still import only `views`, `adapters`, `config` and `domain`. `mypy --strict` covers the tests.

---

## 11. Documentation

- **README:** an "API" section listing both endpoints with a `curl` example and a trimmed response each, a Problem Details example, and a table mapping Java's `/station`, `/station/{reference}` and `/station/{reference}/readingtypes` onto the new paths.
- **PORT_PLAN:** Feature 4 marked done; feature 5's brief notes that the problem handlers, `ReadModelUnavailableError` and the `/api/v1` prefix exist, and that it adds `MeasureNotFoundError` to the problem table.
- **ADR 0004** and the ADR index (section 9).
- No changes to the `Makefile`, `ci.yml` or pre-commit config: the end-to-end test runs in the existing integration job.

---

## 12. Decisions in this design

1. **`ReadModelUnavailableError` in the read model port**, raised for `OperationalError`, `InterfaceError` and the pool's `TimeoutError` only. Other database errors stay `500`.
2. **Problem `type` values:** `/problems/station-not-found`, `/problems/service-unavailable`, `/problems/validation-error`; `about:blank` otherwise.
3. **`500`s come from a pure ASGI middleware inside CORS**, so the browser can read them.
4. **Explicit `from_dto` mapping**, no `from_attributes`.
5. **All schema fields required**, nullable ones included.
6. **Strong SHA-256 `ETag`** over the body bytes, `max-age` 300 by default (*).
7. **Problem handlers cover the whole app**, not only `/api/v1`.
8. **ADR 0004** for the error format.

---

## 13. Changes after code review (2026-12-18)

The review of the first commit led to these changes, all reflected above:

- The pool's `TimeoutError` is translated to `ReadModelUnavailableError` (`503`), not left as a `500` (§4).
- `HEAD` is answered on both routes, and `405` lists `GET, HEAD` (§6).
- An outage logs one warning, then debug, then info on recovery (§4).
- `instance` and logged paths are percent-encoded; non-standard statuses keep their code (§7).
- No trailing-slash redirect (§6). The OpenAPI document shows the caching headers and the `304` (§6, §8).
- `_document_problems` always drops FastAPI's validation schemas instead of searching the document text for them.
