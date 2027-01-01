# Design: Daily Maximums Table

**Feature:** `daily-maximums-table`
**Stage:** 2 of 3 (Design). Approved 2027-01-01.
**Requirements:** [`requirements.md`](requirements.md), approved 2027-01-01

## 1. Overview

```mermaid
flowchart LR
  I["Ingestor"] -- "adds readings" --> R[("station_reading<br/>527 million rows")]
  R -- "new readings only" --> S["Refresh step<br/>runs after each load"]
  S --> M[("daily_maximum<br/>about 12.5 million rows")]
  M -- "read only" --> A["API"] --> W["Station page graph"]
```

The refresh remembers the last reading it dealt with, and only looks at readings added since. So the first fill and the daily update are **the same step**. The first fill simply starts from the beginning.

| Repository | File | Change |
| --- | --- | --- |
| `river-levels-api` | `db/daily_maximums.sql` (new) | Creates the table and the refresh. Tested here |
| | `src/river_levels/views/sql.py` | The daily query reads the table |
| | `tests/integration/` | Loads the new file, and compares the table with the raw readings |
| | `README.md`, `docs/PORT_PLAN.md`, `docs/adr/0008-daily-maximums-table.md` (new) | Documentation |
| `river-levels-infra` | `terraform/server/daily-maximums.sql` (new) | The same file, copied |
| | `terraform/server/run-ingestor.sh` | Runs the refresh after the ingestor |
| | `terraform/server/ingest.sh` | Adds `ingest refresh`, and refreshes after `ingest stop` |
| | `terraform/server/river-levels-ingest.service` | Stops a refresh cleanly |
| | `terraform/server.tf`, `README.md` | Puts the new file on the server, and explains the first fill |

The website and the Java ingestor don't change.

## 2. The tables

**`daily_maximum`**

| Column | Type | Meaning |
| --- | --- | --- |
| `station_reading_type_id` | `bigint` | The measure: the id of its row in `station_reading_type` |
| `day` | `date` | The UTC day |
| `max_value` | `double precision` | The highest usable reading that day |

The key is the measure and the day, so there can only be one row for each. The key's index also holds `max_value`, so a graph is read from a few neighbouring pages of the index without visiting the table.

**`daily_maximum_progress`** has one row with one number: the id of the last reading dealt with.

Both belong to the `ingestor` login, like the other tables. The infra design already lets the API's login read any table the ingestor owns, so it needs nothing extra. Hibernate only adds what its own classes need, so it leaves both tables alone.

## 3. The refresh

`daily_maximums.sql` is safe to run again. It creates the two tables if they are missing, and defines:

- `add_next_daily_maximums()`, which deals with the next 5 million readings, and says whether there was anything to do
- `refresh_daily_maximums()`, which repeats that until nothing is left, saving after each batch

```mermaid
flowchart TD
  P["Read the last reading id dealt with"] --> Q{"Any newer readings?"}
  Q -- "no" --> E["Finished"]
  Q -- "yes" --> B["Take the next 5 million.<br/>Work out the maximum for each measure and day"]
  B --> U["Add each new day.<br/>Raise an existing day if the new value is higher"]
  U --> S["Save the rows and the new last id together"] --> P
```

- **Backfills work with no special handling.** An older year gets new ids when it is loaded, so it counts as new. The file's date is never used.
- **Stopping is safe.** A batch is saved with its progress or not at all. The next run carries on from there.
- **The API keeps reading** while it runs, and sees each batch once it is saved.
- **The rules** are those of today's query: UTC days, measures kept apart, no `NaN` or infinite values, and only readings whose two station ids agree.

It relies on two facts about the ingestor: it only adds readings, and only one load runs at a time. If readings are ever changed or deleted, the table has to be rebuilt (section 6).

## 4. On the server

`run-ingestor.sh` gets one more step, after the ingestor:

1. Run `daily-maximums.sql`, as the `ingestor` login, inside the database container.
2. Run the refresh.
3. Run `VACUUM (ANALYZE)` on the table, which keeps the index-only reads fast.

| Situation | What happens |
| --- | --- |
| A normal load, scheduled or by hand | The refresh runs when the load finishes |
| The ingestor crashes part way | The refresh still runs, for the days that were saved. The run is then marked as failed |
| `ingest stop` during a load | The load stops, then a refresh starts for the days that were saved |
| `ingest stop` during a refresh | The refresh stops. The next run carries on |
| The refresh fails | The readings are kept. The error is in `ingest log`, and the run is marked as failed |

### The first fill

There is one new command:

```
ingest refresh      update the daily maximums without loading anything
```

The first time, it fills the whole table. It runs in the same background service as a load, so:

- it carries on if you disconnect
- it can't run at the same time as a load
- `ingest log` shows progress, such as `done up to reading 250000000 of 527000000`
- `ingest status` shows whether it is running, or how the last run ended

## 5. The API

`DAILY_MAX_SQL` becomes:

```sql
SELECT d.day, t.measure AS measure_id, max(d.max_value) AS max_value
FROM public.daily_maximum AS d
JOIN public.station_reading_type AS t ON t.id = d.station_reading_type_id
WHERE t.station_id = :station_id
  AND t.measure IN :measure_ids
  AND d.day BETWEEN :start AND :end
GROUP BY d.day, t.measure
ORDER BY d.day, t.measure COLLATE "C"
```

The `max` stays because the database allows two rows for one measure, and today's query combines them.

Nothing else in the API changes: the port, the route, the response and the caching stay as they are. If the table is missing or can't be read, the existing error handling already returns a `500` and logs the cause. Only the daily graph is affected.

## 6. Releasing it

1. Merge and apply the infra change. This **replaces the server**, as any change to its files does, so the database is off for about 5 minutes. The readings are on their own disk and stay.
2. Run `ingest refresh`, and wait for it to finish.
3. Promote the new API version, then run `site release`.

The order matters: if step 3 comes first, the graph shows an error until the first fill has finished. An older API version still works afterwards, because nothing it uses has changed.

**To rebuild the table,** the README will give two commands: one empties the table and resets its progress, and the other is `ingest refresh`. The graph has gaps until it finishes.

### Working beside the other infra change

`feature/api-client-server` is being worked on in the same folder, and also changes `server.tf`, the README and how the server starts. It doesn't touch the three ingest files changed here. I suggest building the infra part here **after that branch is merged**, which avoids conflicts and also means its `api` login and `site` command are in place. The API part doesn't have to wait.

## 7. Testing

**API repository**

1. The test database loads `daily_maximums.sql` and refreshes it from the seed readings.
2. For every seeded station, the table gives the same answers as the old raw query, which moves into the tests.
3. A refresh covers: nothing new, an older year added, a higher value and a lower value for an existing day, `NaN`, and running twice.
4. A missing table gives a `500`, and the station list and search still work.
5. The existing daily readings tests pass with the same expected responses.

**Infra repository:** `make check`, then the changed scripts against a throwaway database, including each row of the table in section 4.

**On the server:** open a few stations' graphs, and check memory and disk while the first fill runs.

## 8. What I tried

I ran the tables and the refresh in a throwaway PostgreSQL 18.6 container on the Mac, limited to 1.8 GB of memory, with the seed data and about 21 million made-up readings.

| Check | Result |
| --- | --- |
| The table against the raw readings | No differences |
| An older day, a higher value, a lower value and a `NaN` | All handled correctly |
| Stopped part way, then run again | Carried on from the last saved batch, with the right result |
| A read-only login | Can read the table, can't change it |
| The query for 12 months of one measure, with 13 million rows in the table | About 1.5 milliseconds |
| The same for 1,827 days | About 2 milliseconds |
| Size of a full table of 13 million rows | 1.5 GB, half as much again as the earlier 1 GB estimate. 30 GB is free |
| Refreshing 21 million readings | 14 seconds |

At that speed the full 527 million would take about 6 minutes on the Mac. The server's processor and disk are slower, so allow an hour or more. That is a guess until it runs there.

## 9. Decisions

1. **Update from new readings only** *(recommended)*. The alternative is to work out whole days again after each load. That needs a search of all 527 million readings by date, which has no index.
2. **Two copies of the SQL file**, one in each repository. The API repository has the database tests, and the server needs the file. A comment at the top of each will say to change both.
3. **`ingest refresh` as the command name**, beside the other `ingest` commands.

## 10. Requirements covered

| Requirement | Section |
| --- | --- |
| 1 The graph's data comes back quickly | 2, 5, 8 |
| 2 The endpoint behaves as it does now | 5, 7 |
| 3 What the table must contain | 2, 3 |
| 4 Building the table | 3, 4 |
| 5 The table is kept up to date | 3, 4, 6 |
| 6 Safe to release | 5, 6 |
| 7 Local set-up | 7. The README gives the same two steps for a local database |
| 8 Testing and documentation | 1, 7 |
