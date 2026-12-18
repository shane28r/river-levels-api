# ADR 0005: Daily readings take UTC dates

**Status:** Accepted (2026-12-18)

## Context

The Java daily readings endpoint took ISO instants for `start` and `end`, silently ignored a value it couldn't parse, and returned one maximum per day across every measure at a station. Its limit was five years, but its error message said 365 days.

The values are daily maxima of UTC days, and the read model's `daily_max_readings` takes inclusive dates. An instant would have to be cut to a day somewhere, and a time of day in it would mean nothing. Pydantic's lax `date` type, which FastAPI uses for a `date` query parameter, also accepts `2026-12-01T00:00:00` and Unix timestamps such as `1733011200`, so a plain `date` parameter would quietly accept both.

## Decision

- **`start` and `end` are `YYYY-MM-DD` dates only**, inclusive, meaning UTC days. The text is checked against `[0-9]{4}-[0-9]{2}-[0-9]{2}` before Pydantic parses it, so datetimes, timestamps and other scripts' digits are a `422`.
- **Defaults count both ends.** With neither date, the range is the last 365 days up to today (UTC). With one date, the other is 364 days away. The response echoes the dates used.
- **The limit is a setting**, `RIVER_LEVELS_DAILY_READINGS_MAX_DAYS`, default 1827 (five years), at least 365 so the default range always fits. The error message names the real limit.
- **The rules live in a plain module**, `entrypoints/api/date_range.py`, with today and the limit passed in. Range errors are raised as FastAPI `RequestValidationError`s, so they reach the client as the same `422` problem as a bad value, before the read model is called. No message repeats the client's input.
- **`end` may be at most `9999-12-30`**: the read model queries up to the start of the day after `end`.
- **A repeated or unknown query parameter is a `422`.** FastAPI would otherwise take the last copy of a repeated parameter and ignore an unknown one, so `?start=bad&start=2026-12-01` or a misspelt `strat` would silently give a different range than the client meant.
- **A default range is not cached past midnight UTC**: with no dates, `max-age` is the smaller of the setting and the seconds left in the UTC day.

## Consequences

- The frontend sends dates, not instants. A user outside UTC sees UTC days; a time zone parameter could be added later without changing these defaults.
- Every bad date, reversed range or over-long range is a `422` listing each problem, instead of being ignored.
- Daily averages or minimums can later add a `statistic` parameter (default `max`) without changing this contract.
