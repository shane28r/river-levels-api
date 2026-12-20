# ADR 0006: Search an in-memory index, not the database

**Status:** Accepted (2026-12-20)

## Context

The frontend's search box asks `GET /api/v1/search/stations` for matches as the user types, so one user finding one station sends a request per keystroke. Querying the database for each of them would mean a dozen queries to find one station, for data that changes every 15 minutes at most.

The database belongs to the Java ingestor ([ADR 0002](0002-read-the-java-schema.md)), so this project can't add `pg_trgm`, a full-text index or any other index to make such queries cheap. There are a few thousand stations, and the fields worth searching (label, town, river name and reference) come to well under a megabyte.

## Decision

- **Each API process keeps one immutable index** of every station's searchable fields, loaded through the read model port (`StationReadModel.list_searchable_stations()`, which reuses the station list's SQL). Names are split into case-folded words once, when the index is built.
- **Matching and ranking are plain Python** in `views/search.py`: word-prefix matching over label, town and river name, prefix matching on the reference, and six ranking tiers. The SQL and fake read models only supply stations, so there is one copy of the rules, and the unit tests pin them without a database.
- **`views/search_cache.py` decides when to reload**: after `RIVER_LEVELS_SEARCH_INDEX_TTL_SECONDS` (default 300, counted from the end of a load), with a single loader at a time, the stale copy served to other requests while it loads, and the stale copy kept, with a 30-second back-off, when a reload can't reach the database. Only a search with no copy at all waits for a load, or gets a `503`.
- **The index is loaded on the first search, not at startup**, so the app still starts when the database is down.
- Both modules are framework-free, enforced by import-linter, and live in `views/` with the rest of the read side.

## Consequences

- A typing user costs no database queries; a search is a scan over a few thousand short strings, a few milliseconds. `scripts/search_benchmark.py` measures it.
- A new or renamed station takes up to the time to live to appear in search, plus the client's `max-age`. The station list and detail endpoints are unaffected and stay uncached in the process.
- Each API process holds its own copy and reloads it on its own schedule. With several processes, two consecutive requests may briefly see different copies.
- Typo tolerance or accent folding can be added in Python later without a database change.
- If the station count grew by orders of magnitude, or search needed fields the ingestor doesn't keep, a database-side search would need revisiting.
