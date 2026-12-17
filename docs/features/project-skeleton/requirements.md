# Requirements: Project Skeleton and Minimal CI

**Feature:** `project-skeleton`
**Stage:** 1 of 3 (Requirements). Awaiting approval.
**Source:** `docs/OVERVIEW.md`, Phase 0 (trimmed)

## Introduction

This feature sets up the foundation of the river levels backend: a Python 3.12 package under `src/river_levels/`, managed with uv. It adds Ruff, mypy in strict mode, pytest and import-linter. It includes a minimal FastAPI app that serves a `/health` endpoint, and a GitHub Actions workflow that runs every check on each push and pull request.

The goal is a repository that anyone can clone and get running with one or two commands. From the first commit, quality checks are automated, and the layer rules in the overview are enforced rather than just documented.

### In scope

- Project metadata and dependencies in `pyproject.toml`, with `uv.lock` committed
- The `src/river_levels/` package with empty layer packages (`domain`, `service_layer`, `adapters`, `entrypoints`)
- Typed settings loaded from the environment
- A FastAPI application factory and a `/health` endpoint
- Ruff (lint and format), mypy strict, pytest with coverage, import-linter layer contracts
- A Makefile (or equivalent) for the common commands
- A GitHub Actions workflow running the checks
- A README covering setup and the common commands

### Out of scope (later features)

- Docker and Docker Compose 
- PostgreSQL, SQLAlchemy and Alembic
- The domain model (the next feature)
- Ingestion from the Environment Agency
- Pre-commit hooks (optional, see Requirement 7)
- LLM features and cloud deployment

---

## Requirements

### Requirement 1: Reproducible project setup

**User story:** As a developer cloning the repository, I want to install everything with one command, so that I can run the project without hunting for dependencies or Python versions.

**Acceptance criteria**

1. WHEN a developer runs `uv sync` in a fresh clone THEN the system SHALL create a virtual environment with Python 3.12 and install all runtime and development dependencies.
2. The repository SHALL pin dependency versions in a committed `uv.lock` file.
3. The repository SHALL declare `requires-python = ">=3.12"` and a `.python-version` file set to 3.12.
4. WHEN the project is installed THEN the system SHALL expose the package as `river_levels` from a `src/` layout, so that tests import the installed package rather than loose files.
5. The repository SHALL group development-only tools (Ruff, mypy, pytest, import-linter and plugins) separately from runtime dependencies.

### Requirement 2: Package structure that reflects the architecture

**User story:** As a developer new to the codebase, I want the folder structure to match the layers described in the overview, so that I can see the intended architecture before any business logic exists.

**Acceptance criteria**

1. The package SHALL contain the subpackages `domain`, `service_layer`, `adapters` and `entrypoints/api`, each with an `__init__.py` and a one-line docstring stating its responsibility.
2. The package SHALL include a `py.typed` marker file.
3. The repository SHALL contain a `tests/` directory split into `unit/` and `integration/`, with a shared `conftest.py`.
4. The structure SHALL NOT include empty placeholder modules for features that are not yet built (for example `orm.py` or `repository.py`).

### Requirement 3: Configuration from the environment

**User story:** As a developer, I want settings to load from environment variables with sensible defaults, so that the same code runs locally, in CI and later in containers.

**Acceptance criteria**

1. The system SHALL define settings in a single typed `Settings` class using pydantic-settings.
2. WHEN an environment variable with the prefix `RIVER_LEVELS_` is set THEN the system SHALL use it to override the matching setting.
3. WHEN no environment variables are set THEN the system SHALL start with defaults suitable for local development.
4. IF a setting has a value of the wrong type THEN the system SHALL fail at startup with a validation error naming that setting.
5. The initial settings SHALL include at least the application environment name, log level and allowed CORS origins.

### Requirement 4: Health endpoint

**User story:** As an operator (and the React frontend), I want a health endpoint, so that I can check the API process is running.

**Acceptance criteria**

1. WHEN a client sends `GET /health` THEN the system SHALL respond with HTTP 200 and a JSON body containing `{"status": "ok"}`.
2. The response body SHALL include the application version, read from the installed package metadata.
3. The `/health` response SHALL be described by a Pydantic response model, so that it appears correctly in the OpenAPI schema.
4. WHEN a client requests `/docs` THEN the system SHALL serve the generated OpenAPI documentation.
5. The application SHALL be created by a factory function (`create_app`), so that tests can build an instance with their own settings.
6. WHEN the developer runs the documented run command THEN the system SHALL start a local development server with auto-reload.
7. The application SHALL allow cross-origin requests from the origins listed in settings, so that the React frontend can call it.

### Requirement 5: Automated quality checks

**User story:** As the project owner, I want linting, formatting, type checking and tests to run with single commands, so that quality stays consistent and anyone can verify it quickly.

**Acceptance criteria**

1. WHEN the developer runs the lint command THEN the system SHALL run `ruff check` and `ruff format --check` over `src` and `tests`.
2. WHEN the developer runs the type check command THEN the system SHALL run mypy in strict mode over `src` and `tests`, with the Pydantic mypy plugin enabled.
3. WHEN the developer runs the test command THEN the system SHALL run pytest and report coverage for the `river_levels` package.
4. The repository SHALL provide a Makefile with at least these targets: `install`, `lint`, `format`, `typecheck`, `test`, `check` (all checks) and `run`.
5. IF any check fails THEN the command SHALL exit with a non-zero status.
6. WHEN the skeleton is complete THEN all checks SHALL pass with no warnings suppressed by blanket ignores.

### Requirement 6: Enforced layer boundaries

**User story:** As a contributor, I want the dependency rule enforced by a tool, so that I can trust the architecture holds as the code grows.

**Acceptance criteria**

1. The repository SHALL configure import-linter contracts in `pyproject.toml`.
2. The contracts SHALL forbid `river_levels.domain` from importing `service_layer`, `adapters`, `entrypoints`, FastAPI, SQLAlchemy, httpx or Pydantic.
3. The contracts SHALL forbid `river_levels.service_layer` from importing `adapters` or `entrypoints`.
4. The contracts SHALL enforce the layer order `entrypoints` → `service_layer` → `domain`, with `adapters` sitting beside `service_layer` and depending only on `domain`.
5. WHEN a module breaks a contract THEN the architecture check SHALL fail with a message naming the offending import.
6. The `check` command SHALL include the architecture check.

### Requirement 7: Continuous integration

**User story:** As the project owner, I want every push and pull request checked automatically on GitHub, so that broken code is caught before it is merged and the build status is visible to everyone.

**Acceptance criteria**

1. WHEN code is pushed to any branch, or a pull request is opened or updated, THEN GitHub Actions SHALL run the workflow.
2. The workflow SHALL install uv, set up Python 3.12 and run `uv sync --locked`, so that CI fails if `uv.lock` is out of date.
3. The workflow SHALL run lint, format check, type check, architecture check and tests as separate, clearly named steps.
4. IF any step fails THEN the workflow SHALL fail and show which step failed.
5. The workflow SHALL cache uv's downloads between runs.
6. WHEN a newer commit is pushed to the same branch THEN the workflow SHALL cancel the in-progress run for the older commit.
7. The README SHALL show a CI status badge.
8. *(Optional)* The repository MAY include a `.pre-commit-config.yaml` running Ruff and mypy before each commit.

### Requirement 8: Developer documentation

**User story:** As someone reviewing this repository for the first time, I want a short README, so that I understand what the project is and how to run it within a couple of minutes.

**Acceptance criteria**

1. The README SHALL state the project's purpose in two or three sentences and link to `docs/OVERVIEW.md`.
2. The README SHALL list the prerequisites (uv) and the commands to install, run, test and check the project.
3. The README SHALL list the current state of the roadmap, marking which phases are done.
4. The README SHALL state that the project is developed with AI assistance, consistent with `docs/OVERVIEW.md`.

---

## Open questions

1. **Branch protection:** should CI be a required check on `main`? This is set in the GitHub repository settings, not in code. I suggest turning it on once the first workflow run is green.
2. **Makefile or a Python task runner:** a Makefile is the most familiar option for most Python developers. `just` or `poe` are alternatives if you prefer them.
3. **Pre-commit hooks:** these are marked optional (Requirement 7.8). Do you want them in this feature?
