# ADR 0008: Daily maximums come from a small table

**Status:** Accepted (2027-01-01)

## Context

The daily readings endpoint worked out each day's maximum from the raw readings. With about 527 million readings on the server, one station's year didn't finish in 40 seconds, and the website gives up after 10.

An index on station and time would fix that without a new table, but it needs about 26 GB of a disk with 30 GB free, and grows every year. ADR 0002 put off "a per-measure daily view" until this service owns the schema. That can't wait any longer, and this service still doesn't own it.

## Decision

- **A table, `daily_maximum`, holds one row per reading type and UTC day.** The API reads it and never the raw readings. The endpoint's requests and responses don't change.
- **Whatever loads the readings fills the table, not the API.** On the server that is a step straight after the ingestor, in `river-levels-infra`. The API's connection stays read-only, as ADR 0002 decided.
- **It is updated from new readings only.** `daily_maximum_progress` remembers the last reading id dealt with. Ids only go up, so a backfilled old year counts as new. The first fill is the same step, starting from nothing.
- **The definition is in `db/daily_maximums.sql`,** apart from `db/schema.sql`, which stays an unedited dump of the ingestor's schema. It is tested here, and `river-levels-infra` holds a copy.
- **If the table is missing, the endpoint fails** with a `500`. Falling back to the raw readings would be too slow to help, and an empty graph would look like a station with no readings.

## Consequences

- A year of one measure is read from a few pages of an index, however many years are stored.
- The table has to be filled before this version of the API goes live. Afterwards, the graph lags a load until the refresh has run.
- The table takes about 1.5 GB for 13 million rows.
- It relies on readings only being added. If any are changed or deleted, the table must be emptied and refreshed.
- The SQL file exists in two repositories, and both copies must change together.
- This narrows ADR 0002's "schema fixes wait": the ingestor still owns its own tables, and this one is worked out from them. If this service takes over the schema, the table moves into its migrations.
