# ADR 0001: `float` for measured values

**Status:** Accepted (2026-12-17)

## Context

The domain holds measured values: typical range bounds, daily maximum readings, and station coordinates. The source database stores all of these as `double precision`, and the API returns them as JSON numbers.

The domain only compares these values, for example a reading against a station's typical range. It never adds them up or does money-like arithmetic where rounding would accumulate.

Python offers `float` (an IEEE 754 double, the same as the database) and `Decimal` (exact decimal arithmetic).

## Decision

Use `float` for measured values in the domain. Reject NaN and infinity when an object is built, and when a value is classified, so a non-finite number can never produce a silent, wrong answer.

## Consequences

- No conversion layer is needed between the database driver, the domain and the API schemas: all three already use doubles.
- No false precision. A `Decimal` built from a double shows its binary error in full (`Decimal(0.1)` is `0.1000000000000000055511151231257827…`), which would be misleading in responses.
- Exact decimal arithmetic is not available. It is not needed for comparisons against a typical range.
- Equality between computed floats can surprise (`0.1 + 0.2 != 0.3`). The domain compares stored values with stored bounds and does no arithmetic on them, so this does not arise today.
- If the schema moves to `NUMERIC` under a migration tool this project owns, this decision is revisited in a new ADR.
