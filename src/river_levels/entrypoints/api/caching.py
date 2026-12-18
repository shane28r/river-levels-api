"""HTTP caching for read endpoints: a strong ``ETag``, ``304 Not Modified`` and ``Cache-Control``.

The tag is the SHA-256 of the exact body bytes, recomputed on every request from fresh data.
Nothing is cached in the process: a ``304`` saves the transfer, not the query.
"""

import hashlib
from typing import Any

from fastapi import Request, Response
from pydantic import BaseModel

# OpenAPI entries for a cached endpoint: the 200's caching headers, and the 304.
CACHED_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "headers": {
            "ETag": {
                "description": "Strong tag of the body. Send it back in `If-None-Match`.",
                "schema": {"type": "string"},
            },
            "Cache-Control": {
                "description": "`public, max-age=<seconds>` (`RIVER_LEVELS_CACHE_MAX_AGE_SECONDS`)",
                "schema": {"type": "string"},
            },
        }
    },
    304: {
        "description": "Not Modified: the `If-None-Match` tag is current. No body.",
        "headers": {"ETag": {"description": "The current tag", "schema": {"type": "string"}}},
    },
}


def cached_json_response(request: Request, body: BaseModel, max_age_seconds: int) -> Response:
    """``body`` as JSON with ``ETag`` and ``Cache-Control``, or a ``304`` if the client has it."""
    content = body.model_dump_json().encode()
    etag = f'"{hashlib.sha256(content).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={max_age_seconds}"}
    if if_none_match(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content, media_type="application/json", headers=headers)


def if_none_match(header: str | None, etag: str) -> bool:
    """Whether an ``If-None-Match`` header matches ``etag``.

    The header is a comma-separated list of tags, or ``*``. Weak tags (``W/"..."``) match by
    their value, the weak comparison RFC 9110 prescribes for ``If-None-Match``.
    """
    if header is None:
        return False
    for candidate in header.split(","):
        tag = candidate.strip()
        if tag == "*" or tag.removeprefix("W/") == etag:
            return True
    return False
