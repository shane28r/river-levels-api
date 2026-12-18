"""Errors as RFC 9457 Problem Details (``application/problem+json``).

Every error status, ``type`` and title is defined here, in one place: routes never catch
exceptions. Domain errors map to problems through ``DOMAIN_PROBLEMS``; an unmapped domain error,
or any other unexpected exception, is a logged ``500`` with a generic detail.
See ``docs/adr/0004-problem-details.md``.
"""

import logging
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from river_levels.domain.exceptions import (
    DomainError,
    MeasureNotFoundError,
    StationNotFoundError,
)
from river_levels.views import ReadModelUnavailableError

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
RETRY_AFTER_SECONDS = 30
INTERNAL_ERROR_DETAIL = "An unexpected error occurred."
UNAVAILABLE_DETAIL = "Station data is temporarily unavailable. Try again later."
_SCHEMA_REF = "#/components/schemas/ProblemDetail"
# RFC 3986 path characters that stay as they are; everything else is percent-encoded.
_PATH_SAFE = "/:@!$&'()*+,;=-._~"


class ProblemDetail(BaseModel):
    """An RFC 9457 problem. Extension members, such as ``errors``, are allowed."""

    model_config = ConfigDict(
        extra="allow",
        frozen=True,
        json_schema_extra={
            "examples": [
                {
                    "type": "/problems/station-not-found",
                    "title": "Station not found",
                    "status": 404,
                    "detail": "No station with reference 'NOPE'",
                    "instance": "/api/v1/stations/NOPE",
                }
            ]
        },
    )

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str


@dataclass(frozen=True, slots=True)
class ProblemType:
    """A kind of problem: its ``type`` URI, title and status."""

    type: str
    title: str
    status: int


# Relative URIs: a client resolves them against the request URL. Stable once published.
STATION_NOT_FOUND = ProblemType("/problems/station-not-found", "Station not found", 404)
MEASURE_NOT_FOUND = ProblemType("/problems/measure-not-found", "Measure not found", 404)
SERVICE_UNAVAILABLE = ProblemType("/problems/service-unavailable", "Service unavailable", 503)
VALIDATION_ERROR = ProblemType("/problems/validation-error", "Request validation failed", 422)
INTERNAL_ERROR = ProblemType("about:blank", HTTPStatus.INTERNAL_SERVER_ERROR.phrase, 500)

# Domain exceptions that are normal answers, not faults. Subclasses map like their parent.
DOMAIN_PROBLEMS: dict[type[DomainError], ProblemType] = {
    StationNotFoundError: STATION_NOT_FOUND,
    MeasureNotFoundError: MEASURE_NOT_FOUND,
}


class ProblemResponse(JSONResponse):
    """A Problem Details response. Never cached."""

    media_type = PROBLEM_MEDIA_TYPE


def problem_response(
    problem: ProblemType,
    detail: str,
    instance: str,
    *,
    headers: Mapping[str, str] | None = None,
    **extensions: Any,
) -> ProblemResponse:
    """Build the response for ``problem``, with ``Cache-Control: no-store``."""
    body = ProblemDetail(
        type=problem.type,
        title=problem.title,
        status=problem.status,
        detail=detail,
        instance=instance,
        **extensions,
    )
    return ProblemResponse(
        body.model_dump(mode="json"),
        status_code=problem.status,
        headers={**(headers or {}), "Cache-Control": "no-store"},
    )


def request_instance(scope: Scope) -> str:
    """The request path as a URI reference, for ``instance`` and for logs.

    Starlette decodes the path, so it can hold spaces, newlines or other characters that are
    not valid in a URI (and would forge log lines). They are percent-encoded again here. The
    query string is left out.
    """
    path: str = scope["path"]
    return quote(path, safe=_PATH_SAFE)


def _phrase(status: int) -> str:
    """The reason phrase for ``status``, or a plain fallback for a non-standard code."""
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def internal_error_response(instance: str) -> ProblemResponse:
    """The generic ``500``: it never says what went wrong."""
    return problem_response(INTERNAL_ERROR, INTERNAL_ERROR_DETAIL, instance)


async def _http_exception(request: Request, exc: Exception) -> Response:
    """No route (``404``), wrong method (``405``) and any other ``HTTPException``."""
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101 - registered for this type only
    phrase = _phrase(exc.status_code)
    problem = ProblemType("about:blank", phrase, exc.status_code)
    detail = exc.detail if isinstance(exc.detail, str) else phrase
    return problem_response(problem, detail, request_instance(request.scope), headers=exc.headers)


async def _validation_error(request: Request, exc: Exception) -> Response:
    """``422`` with each error's location, message and type, never the input it rejected."""
    assert isinstance(exc, RequestValidationError)  # noqa: S101 - registered for this type only
    errors = [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    count = len(errors)
    detail = f"The request has {count} invalid value{'' if count == 1 else 's'}"
    return problem_response(
        VALIDATION_ERROR, detail, request_instance(request.scope), errors=errors
    )


async def _domain_error(request: Request, exc: Exception) -> Response:
    """Map a domain exception through ``DOMAIN_PROBLEMS``. An unmapped one is a bug: ``500``."""
    assert isinstance(exc, DomainError)  # noqa: S101 - registered for this type only
    instance = request_instance(request.scope)
    for cls in type(exc).__mro__:
        problem = DOMAIN_PROBLEMS.get(cls)
        if problem is not None:
            return problem_response(problem, str(exc), instance)
    logger.error("Unmapped domain error on %s %s", request.method, instance, exc_info=exc)
    return internal_error_response(instance)


async def _unavailable(request: Request, exc: Exception) -> Response:
    """``503``: the read model can't reach its data store. It has already logged why."""
    return problem_response(
        SERVICE_UNAVAILABLE,
        UNAVAILABLE_DETAIL,
        request_instance(request.scope),
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


def install_problem_handlers(app: FastAPI) -> None:
    """Register the handlers, and describe ``ProblemDetail`` in the OpenAPI document.

    Handlers are registered for Starlette's ``HTTPException``, not FastAPI's subclass, so the
    router's own ``404`` and ``405`` are caught too. They apply to the whole app.
    """
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(ReadModelUnavailableError, _unavailable)
    _document_problems(app)


def problem_response_doc(description: str) -> dict[str, Any]:
    """An OpenAPI ``responses`` entry whose body is ``ProblemDetail``."""
    return {
        "description": description,
        "content": {PROBLEM_MEDIA_TYPE: {"schema": {"$ref": _SCHEMA_REF}}},
    }


COMMON_PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    500: problem_response_doc("Unexpected error"),
    503: problem_response_doc("The station data store is unavailable"),
}


def _document_problems(app: FastAPI) -> None:
    """Add ``ProblemDetail`` to the schema components, use it for every ``422``, drop ``HEAD``.

    The responses refer to the schema by ``$ref`` under ``application/problem+json``, which
    FastAPI can't express through ``model=``, so the component is added here.
    """
    build_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        with warnings.catch_warnings():
            # A GET and HEAD route shares one operation id; the HEAD operations are dropped
            # below, and real duplicates are still reported after that.
            warnings.filterwarnings("ignore", "Duplicate Operation ID", UserWarning)
            schema = build_openapi()
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components["ProblemDetail"] = ProblemDetail.model_json_schema()
        for operations in schema.get("paths", {}).values():
            # Routes that answer HEAD document only their GET: HEAD is GET without the body.
            if "get" in operations:
                operations.pop("head", None)
            for operation in operations.values():
                responses = operation.get("responses", {})
                if "422" in responses:
                    responses["422"] = problem_response_doc("Request validation failed")
        _warn_on_duplicate_operation_ids(schema)
        # Every 422 now uses ProblemDetail, so FastAPI's own validation schemas are unused.
        components.pop("HTTPValidationError", None)
        components.pop("ValidationError", None)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign] # FastAPI's documented way to extend it


def _warn_on_duplicate_operation_ids(schema: dict[str, Any]) -> None:
    seen: set[str] = set()
    for operations in schema.get("paths", {}).values():
        for operation in operations.values():
            operation_id = operation.get("operationId")
            if operation_id in seen:
                warnings.warn(f"Duplicate Operation ID {operation_id}", UserWarning, stacklevel=3)
            seen.add(operation_id)


class UnhandledErrorMiddleware:
    """Turn an exception no handler took into a logged ``500`` problem.

    A pure ASGI middleware, added inside ``CORSMiddleware`` so the browser can read the ``500``
    (Starlette's own error middleware sits outside CORS). If the response had already started,
    a second one can't be sent, so the exception is re-raised.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            if response_started:
                raise
            instance = request_instance(scope)
            logger.exception("Unhandled error on %s %s", scope["method"], instance)
            await internal_error_response(instance)(scope, receive, send)
