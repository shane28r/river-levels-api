# Implementation Plan: Daily Maximums Table

**Feature:** `daily-maximums-table`
**Stage:** 3 of 3 (Implementation Planning). Approved 2027-01-01.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2027-01-01
**Status:** Tasks 1 to 6 done 2027-01-01

Each task lists the requirements it covers (`R4.1` means Requirement 4, criterion 1) and the tasks that must come first. Nothing is committed, pushed or applied until Shane says so.

| Part | Repository | Branch | Can start |
| --- | --- | --- | --- |
| A | `river-levels-api` | `feature/daily-maximums-table`, from the latest `main` | Now |
| B | `river-levels-infra` | `feature/daily-maximums-table`, from the latest `main` | Once `feature/api-client-server` is merged |
| C | The server | None | Once B is merged |

**Names both repositories rely on, so they mustn't change in one alone:** the tables `daily_maximum` and `daily_maximum_progress`, the procedure `refresh_daily_maximums()`, and the database login `ingestor`.

```mermaid
graph LR
  T1[1 SQL file] --> T2[2 test database]
  T2 --> T3[3 refresh tests]
  T2 --> T4[4 API query]
  T3 --> T5[5 docs + ADR]
  T4 --> T5
  T5 --> T6[6 checks]
  T6 --> T7[7 run after a load]
  T7 --> T8[8 ingest refresh + stop]
  T8 --> T9[9 infra README]
  T9 --> T10[10 try it + plan]
  T10 --> T11[11 apply]
  T11 --> T12[12 first fill]
  T12 --> T13[13 release the API]
```

---

## Part A: the API repository

- [x] **1. Add the table and its refresh**
  - New `db/daily_maximums.sql`, as design sections 2 and 3: the two tables, `add_next_daily_maximums()` and `refresh_daily_maximums()`. Safe to run again. No `psql`-only commands, so that the tests can load it.
  - A comment at the top says what it is for, that `river-levels-infra` has a copy, and that both must change together.
  - _Requirements: R3.1 to R3.5, R4.1, R5.2, R5.5_
  - _Depends on: none_

- [x] **2. Put the table in the test database**
  - `tests/integration/conftest.py` loads the new file after the seed data, then refreshes it. `db/schema.sql` and `db/seed.sql` don't change.
  - _Requirements: R7.2, R7.3_
  - _Depends on: 1_

- [x] **3. Test the refresh**
  - The table gives the same answers as the old raw query for every seeded station. The old query moves into the tests for this.
  - A new older day, a higher and a lower value for an existing day, `NaN` and infinite values, nothing new, and running twice.
  - Small batches give the same result as one large one, and a refresh stopped between batches carries on.
  - Emptying the table and its progress, then refreshing, rebuilds it.
  - _Requirements: R3.1 to R3.3, R5.2, R5.3, R5.5, R5.6, R8.1_
  - _Depends on: 2_

- [x] **4. Read the table in the API**
  - Replace `DAILY_MAX_SQL` in `views/sql.py`, as design section 5, and correct its comments. The port, route and response stay the same.
  - Update the integration tests that insert their own readings, so that they refresh the table first. Their expected answers don't change.
  - The query plan test checks for the new table's index, and that `station_reading` isn't read.
  - With the table missing, or not readable, the daily endpoint gives a `500` and logs the cause. The station list, details and search still work.
  - _Requirements: R1.1, R1.3, R2.1 to R2.4, R3.4, R6.2 to R6.4, R8.2, R8.3_
  - _Depends on: 2_

- [x] **5. Documentation**
  - README: the table in place of the suggested large index, how to create and fill it in a local database, and that the first fill must finish before this version is promoted.
  - `docs/adr/0008-daily-maximums-table.md`, its line in the ADR index, and a pointer from ADR 0002.
  - `docs/PORT_PLAN.md`: the lines about the missing index and the per-measure daily view.
  - _Requirements: R6.1, R7.1, R7.3, R8.5, R8.6_
  - _Depends on: 3, 4_

- [x] **6. Check part A**
  - `make check` and `make test-integration` pass, against a throwaway PostgreSQL 18.6. Needs Docker Desktop running.
  - Follow the README's local steps on a throwaway database, and compare the endpoint's replies before and after the change.
  - _Requirements: R2.2, R7.1, R8.4_
  - _Depends on: 5_

**Merging part A is safe before part B,** because nothing goes live until Promote. Don't promote it until task 12 is done.

## Part B: the infrastructure repository

- [ ] **7. Refresh after each load**
  - Copy the SQL file to `terraform/server/daily-maximums.sql`, and add it to `server_files` in `server.tf`.
  - In `run-ingestor.sh`, after the ingestor: load the file as the `ingestor` login, refresh, then `VACUUM (ANALYZE)`.
  - Still refresh if the ingestor crashes, and then mark the run as failed. Don't refresh if it was stopped on purpose: task 8 covers that.
  - Confirm that the API's login can read the new table with no extra step.
  - _Requirements: R4.1, R4.2, R4.8, R5.1, R5.3, R5.4_
  - _Depends on: 6, and `feature/api-client-server` merged_

- [ ] **8. Add `ingest refresh`, and stop cleanly**
  - `ingest refresh` runs the refresh alone, in the same background service as a load, so the two can't overlap.
  - `ingest stop` during a load starts a refresh for the days that were saved. During a refresh, it stops the refresh inside the database too.
  - `ingest status` says how the last run ended. Progress appears in `ingest log`.
  - _Requirements: R4.3 to R4.6, R5.1, R5.3_
  - _Depends on: 7_

- [ ] **9. Update the infra README**
  - The first fill, that it may take an hour or more, `ingest refresh`, what `ingest stop` does now, and how to rebuild the table.
  - _Requirements: R4.9, R5.6, R6.1_
  - _Depends on: 8_

- [ ] **10. Check part B**
  - On the Mac, with a throwaway database: every row of the table in design section 4, and that the two SQL files are identical.
  - The API version from before part A still works with the table in place.
  - `make check` passes. `make plan` replaces the server and the disk's connection, and never `aws_ebs_volume.data`. If it shows anything else, stop and tell Shane.
  - _Requirements: R4.5, R4.7, R5.1, R5.3, R6.5_
  - _Depends on: 9_

## Part C: going live (Shane, or when Shane says so)

- [ ] **11. Merge and apply part B**
  - Not while a load is running. The database is off for about 5 minutes, and the readings stay.
  - _Depends on: 10_

- [ ] **12. Fill the table**
  - `make connect`, then `ingest refresh`. Watch it with `ingest log`.
  - Check memory and free disk while it runs, and compare a few days' maximums with the raw readings when it finishes.
  - _Requirements: R4.3, R4.4, R4.7, R6.1_
  - _Depends on: 11_

- [ ] **13. Release the API**
  - Promote the new version in GitHub, then `site release` on the server.
  - Open several stations' graphs, including one not opened before, and move one to an older 12 months. Each should appear promptly.
  - After the next load, check that the newest day is on the graph.
  - _Requirements: R1.1, R1.2, R1.4, R5.1, R6.1_
  - _Depends on: 6, 12_
