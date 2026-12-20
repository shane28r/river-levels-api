"""Query parameters of the station search, validated before the search index is touched.

``search_query`` normalises ``q``, splits it into terms, checks ``limit`` and rejects a repeated
or unknown parameter, and returns a ``SearchQuery``. Anything wrong is a ``422`` through the
existing validation handler, listing every problem at once, so a bad request never loads the
index. No message repeats the submitted value.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import WithJsonSchema

from river_levels.entrypoints.api.query_parameters import parameter_name_errors
from river_levels.views import normalise_query, query_terms

MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 100
DEFAULT_LIMIT = 10
MAX_LIMIT = 25
QUERY_PARAMETERS = ("q", "limit")

# [0-9], not \d: \d also matches other scripts' digits, such as full-width ones.
_DIGITS = re.compile(r"[0-9]+")

_Q_DESCRIPTION = (
    "What to search for: part of a station's name, river or town, or the start of its "
    "reference. Case is ignored, and spaces at either end or repeated inside are ignored. "
    "Each word must start a word of the label, town or river name, or start the reference; "
    "with several words, every one must match. "
    f"From {MIN_QUERY_LENGTH} to {MAX_QUERY_LENGTH} characters, with at least one letter or "
    "digit and no control characters (such as tabs or newlines)."
)
_LIMIT_DESCRIPTION = (
    f"The most results to return, a whole number from 1 to {MAX_LIMIT}. "
    f"Defaults to {DEFAULT_LIMIT}. `total` in the response counts every match."
)


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """A validated search: the normalised text (echoed back), its terms and the limit."""

    text: str
    terms: tuple[str, ...]
    limit: int


def search_query(
    request: Request,
    q: Annotated[
        str,
        Query(
            description=_Q_DESCRIPTION,
            json_schema_extra={"minLength": MIN_QUERY_LENGTH, "maxLength": MAX_QUERY_LENGTH},
        ),
    ],
    limit: Annotated[
        str | None,
        # Read as text so the rules below decide what's accepted; documented as the integer
        # it has to be.
        WithJsonSchema({"type": "integer", "minimum": 1, "maximum": MAX_LIMIT}),
        Query(description=_LIMIT_DESCRIPTION),
    ] = None,
) -> SearchQuery:
    """Check the parameter names, ``q`` and ``limit``, and collect every error into one ``422``.

    Both arrive as plain text, so the rules here, not Pydantic's lax parsing, decide what is
    accepted: ``limit`` must be plain digits, so ``1e1``, ``+5``, ``10.0`` and `` 5`` are errors.
    """
    errors = parameter_name_errors(request.query_params.multi_items(), QUERY_PARAMETERS)
    text, q_errors = _check_q(q)
    errors.extend(q_errors)
    checked_limit, limit_errors = (DEFAULT_LIMIT, []) if limit is None else _check_limit(limit)
    errors.extend(limit_errors)
    if errors:
        raise RequestValidationError(errors)
    return SearchQuery(text=text, terms=query_terms(text), limit=checked_limit)


def _check_q(raw: str) -> tuple[str, list[dict[str, Any]]]:
    """The normalised query, and the errors in it, if any (at most one)."""
    if any(unicodedata.category(character) == "Cc" for character in raw):
        # Tabs and newlines included: a search box never sends them.
        return "", [_error("q", "must not contain control characters", "value_error")]
    text = normalise_query(raw)
    if len(text) < MIN_QUERY_LENGTH:
        message = f"must be at least {MIN_QUERY_LENGTH} characters"
        return text, [_error("q", message, "string_too_short")]
    if len(text) > MAX_QUERY_LENGTH:
        message = f"must be at most {MAX_QUERY_LENGTH} characters"
        return text, [_error("q", message, "string_too_long")]
    if not query_terms(text):
        return text, [_error("q", "must contain a letter or digit", "value_error")]
    return text, []


def _check_limit(raw: str) -> tuple[int, list[dict[str, Any]]]:
    """The limit, and the errors in it, if any (at most one)."""
    if _DIGITS.fullmatch(raw) is None:
        message = f"must be a whole number from 1 to {MAX_LIMIT}"
        return DEFAULT_LIMIT, [_error("limit", message, "int_parsing")]
    # Leading zeros are harmless. Anything longer than three digits is too big anyway, and
    # int() refuses very long digit strings, so it is never asked to parse one.
    digits = raw.lstrip("0") or "0"
    value = int(digits) if len(digits) <= len(str(MAX_LIMIT)) else MAX_LIMIT + 1
    if value < 1:
        return DEFAULT_LIMIT, [_error("limit", "must be at least 1", "greater_than_equal")]
    if value > MAX_LIMIT:
        message = f"must be at most {MAX_LIMIT}"
        return DEFAULT_LIMIT, [_error("limit", message, "less_than_equal")]
    return value, []


def _error(parameter: str, message: str, error_type: str) -> dict[str, Any]:
    return {"loc": ("query", parameter), "msg": message, "type": error_type}


SearchQueryDep = Annotated[SearchQuery, Depends(search_query)]
