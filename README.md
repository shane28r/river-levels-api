# River Levels API

[![CI](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml/badge.svg)](https://github.com/shane28r/river-levels-api/actions/workflows/ci.yml)

A Python backend that ingests near real-time river level data from the UK Environment Agency flood-monitoring API, stores it, and serves it through a REST API to a React frontend. 

The full plan is in [docs/OVERVIEW.md](docs/OVERVIEW.md). Each feature is specified in [docs/features/](docs/features/) as requirements, design and tasks before any code is written.

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you if needed.
- `make`

## Quick start

```bash
make install   # create the virtual environment and install dependencies
make run       # start the API with auto-reload on http://localhost:8000
```

Then open <http://localhost:8000/docs> for the interactive API docs, or check <http://localhost:8000/health>.

## Commands

| Command | What it does |
|---|---|
| `make install` | Install runtime and development dependencies from `uv.lock` |
| `make run` | Run the API locally with auto-reload |
| `make lint` | Ruff lint and format check |
| `make format` | Apply Ruff fixes and formatting |
| `make typecheck` | mypy in strict mode |
| `make arch` | import-linter: check the layer rules |
| `make test` | pytest with coverage (minimum 90%) |
| `make cov-domain` | Check the domain package is 100% covered (run after `make test`) |
| `make check` | All of the above, in the same order as CI |
| `make hooks` | Install the pre-commit hooks (Ruff and mypy before each commit) |

## Configuration

Settings are read from environment variables prefixed with `RIVER_LEVELS_`, or from a local `.env` file. Copy `.env.example` to `.env` to start. List values are JSON.

| Variable | Default | Meaning |
|---|---|---|
| `RIVER_LEVELS_ENVIRONMENT` | `local` | `local`, `test` or `production` |
| `RIVER_LEVELS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `RIVER_LEVELS_CORS_ORIGINS` | `["http://localhost:5173"]` | Origins allowed to call the API from a browser |

## Project layout

```
src/river_levels/
├── domain/          # entities, value objects and domain errors: no framework imports
├── service_layer/   # use cases, message bus, unit of work
├── adapters/        # database and Environment Agency API implementations
├── entrypoints/api/ # FastAPI app, routes and response schemas
└── config.py        # settings
```

Dependencies point inward: `entrypoints` → `service_layer` / `adapters` → `domain`. import-linter enforces this in CI.

## Roadmap

- [x] Phase 0: project skeleton, tooling and CI
- [x] Phase 1a: domain model (decisions recorded in [docs/adr/](docs/adr/))
- [ ] Phase 1b: persistence
- [ ] Phase 2: ingestion from the Environment Agency
- [ ] Phase 3: read API for the frontend
- [ ] Phase 4: events and alerts
- [ ] Phase 5: hardening

## How this project is built

This project is developed with AI assistance (Claude). The plan, feature specs and design decisions are in [docs/](docs/).
