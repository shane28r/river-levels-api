"""Checks on the names of a request's query parameters, shared by the endpoints that take any.

FastAPI ignores an unknown parameter and keeps the last copy of a repeated one. Both would hide
a client's mistake (a misspelt name silently falling back to a default, or a bad value silently
replaced), so these endpoints reject them as a ``422`` instead.
"""

from collections.abc import Collection, Iterable
from typing import Any


def parameter_name_errors(
    items: Iterable[tuple[str, str]], allowed: Collection[str]
) -> list[dict[str, Any]]:
    """One error per repeated allowed parameter and per unknown parameter, in request order.

    ``items`` are the request's ``(name, value)`` pairs, as ``query_params.multi_items()`` gives
    them. The errors use ``RequestValidationError``'s shape; the ``loc`` names the parameter,
    and no value is ever repeated.
    """
    errors: list[dict[str, Any]] = []
    expected = _expected_names(allowed)
    seen: set[str] = set()
    reported: set[str] = set()
    for name, _ in items:
        if name in reported:
            continue
        if name not in allowed:
            errors.append(
                {
                    "loc": ("query", name),
                    "msg": f"Unknown query parameter; expected {expected}",
                    "type": "extra_forbidden",
                }
            )
            reported.add(name)
        elif name in seen:
            errors.append(
                {
                    "loc": ("query", name),
                    "msg": "must be given at most once",
                    "type": "multiple_values",
                }
            )
            reported.add(name)
        seen.add(name)
    return errors


def _expected_names(allowed: Collection[str]) -> str:
    """``start, end or measure``: the allowed names, in order, for the error message."""
    names = list(allowed)
    if len(names) <= 1:
        return "".join(names) or "no parameters"
    return f"{', '.join(names[:-1])} or {names[-1]}"
