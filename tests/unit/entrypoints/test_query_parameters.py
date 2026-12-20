import pytest

from river_levels.entrypoints.api.query_parameters import parameter_name_errors


def test_allowed_names_given_once_are_fine() -> None:
    assert parameter_name_errors([("q", "wye"), ("limit", "5")], ("q", "limit")) == []


def test_no_parameters_are_fine() -> None:
    assert parameter_name_errors([], ("q",)) == []


def test_errors_come_in_request_order_once_per_name() -> None:
    items = [("x", "1"), ("q", "a"), ("x", "2"), ("q", "b"), ("q", "c")]

    assert parameter_name_errors(items, ("q", "limit")) == [
        {
            "loc": ("query", "x"),
            "msg": "Unknown query parameter; expected q or limit",
            "type": "extra_forbidden",
        },
        {"loc": ("query", "q"), "msg": "must be given at most once", "type": "multiple_values"},
    ]


@pytest.mark.parametrize(
    ("allowed", "expected"),
    [
        (("start", "end", "measure"), "expected start, end or measure"),
        (("q", "limit"), "expected q or limit"),
        (("q",), "expected q"),
        ((), "expected no parameters"),
    ],
)
def test_the_message_lists_the_allowed_names(allowed: tuple[str, ...], expected: str) -> None:
    (error,) = parameter_name_errors([("nope", "1")], allowed)

    assert error["msg"] == f"Unknown query parameter; {expected}"


def test_values_never_appear() -> None:
    errors = parameter_name_errors([("q", "secret"), ("q", "secret2"), ("z", "hidden")], ("q",))

    assert "secret" not in repr(errors)
    assert "hidden" not in repr(errors)
