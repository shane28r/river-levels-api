# API collection

A [Bruno](https://www.usebruno.com/) collection for trying the API by hand and checking it from the command line. Requests are plain `.bru` text files, so they are reviewed and versioned with the code.

| Folder | Requests |
|---|---|
| `health/` | `GET /health` and `GET /health/ready` |
| `stations/` | List stations, get one station, a `304` with `If-None-Match`, and an unknown station (`404`) |
| `daily-readings/` | Default range, a date range, one measure, a `304`, unknown station and measure (`404`), and `422`s for a wrong date format, a time of day, an impossible date, start after end, a range that is too long, and an unknown parameter |
| `search/` | A station search, a search with no results, and a query that is too short (`422`) |

Every request has assertions on the status and the key parts of the body, so a run doubles as a smoke test.

## Install

```bash
brew install --cask bruno        # the desktop app
npm install -g @usebruno/cli     # the `bru` command line runner
```

## Use it

Start the API first (`make run`, on <http://localhost:8000>).

In the app, choose **Open Collection** and pick this `api-collection` folder. The requests work with no environment selected; pick `local` in the top right to use the values in `environments/local.bru` instead.

From the command line, run everything from this folder:

```bash
cd api-collection
bru run -r                            # every request, folders in order
bru run daily-readings                # one folder
bru run -r --env local                # with the local environment's values
bru run -r --reporter-html results.html
```

`bru run` exits non-zero when an assertion fails.

## Variables

The defaults are collection variables in `collection.bru`, so nothing has to be selected. `environments/local.bru` holds the same values, to copy and change: an environment, or `--env-var` on the command line, overrides the defaults.

| Variable | Default | Meaning |
|---|---|---|
| `baseUrl` | `http://localhost:8000` | Where the API runs |
| `apiUrl` | `{{baseUrl}}/api/v1` | The versioned API root |
| `stationReference` | `T1001` | The station to query |
| `measureId` | `T1001-level-stage-i-15_min-mASD` | A measure of that station, for the one-measure request |
| `start`, `end` | `2026-12-01`, `2026-12-02` | The date range for the daily readings requests |

The defaults match the test data in `db/seed.sql`. Against a database with real data, change `stationReference` and `measureId` to a station that exists there, or override them for one run:

```bash
bru run -r --env-var stationReference=<reference> --env-var measureId=<measure id>
```

The two `304` requests send back the `ETag` saved by the request before them ("Get station" and "Daily readings, date range"). A folder run sends them in order; in the app, send the earlier request first.
