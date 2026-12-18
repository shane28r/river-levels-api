"""HTTP caching for read endpoints: a strong ``ETag``, ``304 Not Modified`` and ``Cache-Control``.

The tag is the SHA-256 of the exact body bytes, recomputed on every request from fresh data.
Nothing is cached in the process: a ``304`` saves the transfer, not the query.
"""

import hashlib

from fastapi import Request, Response
from pydantic import BaseModel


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
