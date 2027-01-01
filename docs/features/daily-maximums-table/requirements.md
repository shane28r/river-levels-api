# Requirements: Daily Maximums Table

**Feature:** `daily-maximums-table`
**Stage:** 1 of 3 (Requirements). Approved 2027-01-01.
**Builds on:** `station-read-model` and `daily-readings-api`, both merged
**Pairs with:** `api-client-server` in `river-levels-infra` (requirement 5 and decision 2 there). That feature leaves the table to this one

## Introduction

The station page's main graph shows the highest value of a measure on each day, over 12 months. The API works these out from the raw readings on every request. With the full data on the server, that is far too slow.

This feature has two parts:

1. **Building the table.** A small table holds one row per measure per day. It is filled once from the existing readings, then updated after each load. This runs on the server, straight after the ingestor.
2. **Reading the table.** The API reads the daily maximums from it. The endpoint's requests and responses stay the same.

### What was found

Checked on 2027-01-01. The server figures come from the infrastructure requirements. The rest was read in the code of the API, the website and the ingestor.

| Finding | Why it matters |
| --- | --- |
| The server holds about 527 million readings. One station's daily maximums for a year didn't finish in 40 seconds | The website gives up after 10 seconds, so the graph would fail |
| There are about 6,171 measures and 2,030 loaded days | The table would hold at most about 12.5 million rows, about 1.5 GB (measured with made-up data during the design) |
| One query, `DAILY_MAX_SQL` in `views/sql.py`, works out the daily maximums | The API change is small: what that query reads, plus tests and documents |
| The website uses only each reading's `date` and `max_value`, for the measure it asked for | It needs no change while the response stays the same |
| The ingestor records which files it has loaded, but not which days' readings each file held | Whatever refreshes the table can't assume that a file only holds readings for the date in its name |
| Nothing in this repository can change the database: the API's connection is read-only ([ADR 0002](../../adr/0002-read-the-java-schema.md)) | The API can't fill the table itself. See decision 1 |
| Scheduled loads, loads by hand and backfills all go through one script on the server, `run-ingestor.sh` in `river-levels-infra` | One extra step there covers every kind of load |

### In scope

- A database script that creates the table and updates it
- A step in the server's `run-ingestor.sh` that runs the script after each load
- A one-off first fill from the readings already loaded
- Reading daily maximums from the table, in the API
- The table in the test database and the local set-up
- Documentation, including the change to ADR 0002's position

### Out of scope

- Any change to the Java ingestor, including which readings it keeps (see "Found along the way")
- Any change to the endpoint's parameters, limits, response, errors or caching
- Any change to the website
- Minimums, averages, or periods other than a UTC day

---

## Requirements

### Requirement 1: The graph's data comes back quickly

**User story:** As a visitor, I want the daily graph to appear promptly, so that the site is usable.

**Acceptance criteria**

1. WHEN daily readings are requested THEN the API SHALL read the daily maximums from the table, and SHALL NOT read the raw readings.
2. WHEN 12 months of one measure are requested on the server, with the full data, THEN the response SHALL arrive within 2 seconds, including the first request for a station.
3. The time taken SHALL depend on the range asked for, not on how many years are stored.
4. WHEN the longest allowed range (1,827 days) is requested for every measure of a station THEN the response SHALL arrive within the website's 10-second limit.

### Requirement 2: The endpoint behaves as it does now

**User story:** As the website, I want the same requests to give the same answers, so that I don't have to change.

**Acceptance criteria**

1. `GET /api/v1/stations/{reference}/readings/daily` SHALL keep its parameters, defaults, limits, response fields, ordering, errors and caching headers.
2. For the same readings, the response SHALL be identical to the one worked out from the raw readings.
3. WHEN a day has no stored maximum THEN that day SHALL be left out, as now.
4. The `StationReadModel` port SHALL stay the same, so that only the SQL behind it changes.

### Requirement 3: What the table must contain

**User story:** As the owner, I want its contents defined exactly, so that the graph shows the right values.

**Acceptance criteria**

1. The table SHALL hold, for each measure and each UTC day with at least one usable reading, the highest value of that day.
2. It SHALL hold at most one row for each measure and day.
3. Values SHALL be worked out by the rules the API uses today:
   - a day is a UTC calendar day
   - each measure is separate, so level and flow never mix
   - `NaN` and infinite values are ignored
   - a reading counts only when its own station and its measure's station agree
4. Finding one measure's rows for a range of days SHALL NOT need a scan of the whole table.
5. The design SHALL fix the table's name, columns, types and key before either repository is changed.

### Requirement 4: Building the table

**User story:** As the owner, I want the table built on the server from the readings already there, so that the graph covers every year I've loaded.

**Acceptance criteria**

1. A database script SHALL create the table if it doesn't exist, and fill or update it. Running it again SHALL be safe.
2. The script SHALL run on the server, next to the database. The API SHALL NOT run it.
3. The first fill SHALL cover every day already loaded, without downloading or loading any readings again.
4. The first fill SHALL be started by hand with one command. It SHALL carry on if the owner disconnects, and the owner SHALL be able to see whether it is running, finished or failed.
5. IF the first fill is stopped or fails THEN running the same command again SHALL complete it.
6. The first fill and a load SHALL NOT run at the same time.
7. The first fill SHALL fit in the server's memory and free disk space, and SHALL leave the existing readings unchanged.
8. The table SHALL be readable by the API's own login, which can't change it.
9. The README in `river-levels-infra` SHALL explain the first fill, and say that it reads all the existing readings and so may take a while.

### Requirement 5: The table is kept up to date

**User story:** As the owner, I want new and backfilled days to appear without extra work, so that the graph is always right.

**Acceptance criteria**

1. WHEN the ingestor finishes, after a scheduled load, one run by hand, or a backfill of older years, THEN the script SHALL run straight away, and the table SHALL cover every day it added readings to, without anyone doing extra work.
2. IF a loaded file adds readings to a day that already has a maximum THEN that day's maximum SHALL be corrected.
3. IF a refresh fails or is stopped THEN the loaded readings SHALL be kept, the failure SHALL appear in the ingestor's log, a later refresh SHALL pick up the days it missed, and the existing rows SHALL stay usable.
4. WHILE a refresh runs THEN the API SHALL still be able to read the table.
5. Refreshing twice SHALL give the same result as refreshing once.
6. It SHALL be possible to rebuild the whole table from the raw readings.

### Requirement 6: Safe to release

**User story:** As the owner, I want a clear order for the release, so that the graph is never silently wrong.

**Acceptance criteria**

1. The first fill SHALL be finished on the server before this version of the API is promoted. The README SHALL say so.
2. IF the table is missing, or the API isn't allowed to read it, THEN the endpoint SHALL return an error and log the cause. It SHALL NOT return an empty graph.
3. The station list, station details and search SHALL work without the table.
4. The API SHALL only read the table. Its connection SHALL stay read-only.
5. WHEN an earlier version of the API is promoted again THEN it SHALL still work with the table in place.

### Requirement 7: Local set-up

**User story:** As a developer, I want the table in my local database, so that I can run the API and its tests.

**Acceptance criteria**

1. The README SHALL give the steps to create and fill the table in a local database.
2. The test database SHALL include the table, filled from the existing seed readings by the same rules.
3. `db/schema.sql` SHALL stay an unedited dump of the ingestor's schema. The table's definition SHALL be kept apart from it until a new dump includes it.

### Requirement 8: Testing and documentation

**User story:** As a maintainer, I want proof that the answers haven't changed, so that I can trust the faster query.

**Acceptance criteria**

1. An integration test SHALL check that the table gives the same daily maximums as the current raw-readings query, for every seeded station, including the awkward cases in the seed data.
2. The existing daily readings API tests SHALL pass with no change to the responses they expect.
3. A test SHALL cover the missing table (6.2).
4. `make check` and `make test-integration` SHALL pass.
5. A new ADR SHALL record the table, who owns it, and how that fits with ADR 0002.
6. The README's Performance section SHALL describe the table in place of the large index it suggests today.

---

## Decisions for the owner

### 1. Where the table is built

*Recommended:* on the server, as a step straight after the ingestor. Requirements 4 and 5 are written this way. The script and the extra step would live in `river-levels-infra`, next to `run-ingestor.sh`, and would be built as part of this feature.

| Option | For | Against |
| --- | --- | --- |
| **A. On the server, after the ingestor** *(recommended)* | One step covers every kind of load. It would survive a rewrite of the ingestor | The table is slightly behind until the step has run. This feature changes two repositories, and this one needs the table's definition for its tests |
| B. In the Java ingestor | The readings and maximums are saved together | Changes code that is likely to be rewritten, and still needs a first fill |
| C. In the API | One repository | The API would need to write to the database, which ADR 0002 rules out, and would need its own schedule |

### 2. What happens if the table isn't there

*Recommended:* return an error (requirement 6.2). The alternative is to fall back to the raw readings, but on the server that query outlasts the website's 10 seconds and keeps the disk busy, so it would hide the problem without showing a graph.

---

## Does the website need a change?

No. It sends the same request and reads the same fields.

Two things in the website are related, but not needed for this:

- Its graph can't go back further than January 2022, although readings are loaded from 28 April 2021. This is `EARLIEST_START` in `src/lib/dateWindow.ts`, and the home page says "since 2022" too.
- Its 10-second limit can stay as it is.

## Found along the way: the ingestor skips some readings

This comes from reading `StationReadingsProcessor.java`. Its effect on real data hasn't been measured.

- The first reading for each station in each daily file is never saved. If that was the day's highest, the stored maximum is too low.
- A reading is skipped when it equals the last value seen at that station, even if that value came from a different measure.
- A station whose values don't change all day has no readings for that day, so the graph has a gap.

The graph already has these faults, and the table would copy them. They are separate from this feature, and the owner is dealing with them separately (2027-01-01). If the ingestor is fixed and days are loaded again, requirement 5.6 lets the table be rebuilt.
