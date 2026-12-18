# ADR 0004: Problem Details for errors

**Status:** Accepted (2026-12-18)

## Context

The first `/api/v1` endpoints need one error format that every later endpoint shares. FastAPI's default is `{"detail": ...}`, with a different shape for validation errors (a list of Pydantic errors that echoes the rejected input). The Java API answered an unknown station with a `500`. The React frontend runs on another origin, so every error it should be able to read must carry CORS headers.

The API can't import SQLAlchemy in `entrypoints` (import-linter), so it can't catch a driver's `OperationalError` to tell "the database is down" from a bug.

## Decision

- **Every error is an RFC 9457 Problem Details body**, served as `application/problem+json` with `type`, `title`, `status`, `detail` and `instance` (the request path, percent-encoded, without the query string), and `Cache-Control: no-store`. This covers unknown paths, wrong methods, validation errors, domain errors, an unreachable database and unexpected exceptions, across the whole app. `/health/ready` keeps its own `503` body.
- **One table maps domain exceptions to problems** (`DOMAIN_PROBLEMS` in `entrypoints/api/problems.py`), read by one handler that walks the exception's class hierarchy. Routes never catch exceptions. An unmapped domain exception is a bug, so it is a logged `500`.
- **`type` values are relative URIs** such as `/problems/station-not-found`, one per kind of problem, so clients branch on `type`, not on `detail`. `about:blank` is used where the status says it all (`404` for no route, `405`, `500`). No pages are served at those URIs yet.
- **An unreachable database is a `503`**, with `Retry-After: 30`. The read model translates SQLAlchemy's `OperationalError`, `InterfaceError` and connection pool `TimeoutError` (every connection busy, which is as temporary as an outage) into its own `ReadModelUnavailableError`, which has a fixed message. It logs the driver's message (it names the host, never the password) as one warning per outage, not one per request. Other database errors, such as a changed schema, stay `500`s: they are faults to fix, not outages to wait out.
- **Validation errors list `loc`, `msg` and `type` only**, in an `errors` member. The rejected input is never echoed back.
- **`500`s come from our own ASGI middleware, inside `CORSMiddleware`.** Starlette builds the `500` for an unhandled exception in `ServerErrorMiddleware`, outside CORS, so the browser would see a CORS failure instead of the error. The middleware logs the exception with its traceback and sends a generic `500` problem. If the response had already started, it re-raises, since a second response can't be sent.

## Consequences

- The frontend parses one error shape, and can show "station not found" differently from "try again later" by `type`.
- Feature 5 adds one row to `DOMAIN_PROBLEMS` for `MeasureNotFoundError`; its query parameter errors become `422` problems with no extra code.
- The OpenAPI document needs a small hook to reference `ProblemDetail` under `application/problem+json`, since FastAPI's `model=` only documents `application/json`. FastAPI's own `HTTPValidationError` schema is replaced.
- Relative `type` URIs are stable identifiers once published: renaming one is a breaking change. Serving documentation pages at them can come later without changing any response.
