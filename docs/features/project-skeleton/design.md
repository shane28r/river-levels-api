# Design: Project Skeleton and Minimal CI

**Feature:** `project-skeleton`
**Stage:** 2 of 3 (Design). Awaiting approval.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-17

## 1. Overview

The skeleton is a small, installable Python package. It contains a FastAPI application factory, typed settings, one health route and empty layer packages. Configuration lives in one `pyproject.toml`, a Makefile wraps the common commands, and a single GitHub Actions job runs the same commands as the Makefile.

The main design principle is that **local commands and CI run the same thing**. Each CI step calls a Makefile target, so a green `make check` on a laptop means a green build on GitHub.

### Decisions on the open questions

The requirements were approved without answers to the three open questions, so this design assumes the following. Each is easy to change.

| Question | Assumed answer |
|---|---|
| Branch protection on `main` | Not in code. Recommend turning it on in GitHub settings once the first run is green. |
| Makefile or task runner | **Makefile.** Most developers already know it, and it needs no extra install. |
| Pre-commit hooks | Included as an **optional task** in `tasks.md`, so you can choose at planning time. |

---

## 2. Repository layout

```
river-levels-api/
├── .claude/features/project-skeleton/   # requirements.md, design.md, tasks.md
├── .github/workflows/ci.yml
├── docs/OVERVIEW.md
├── src/river_levels/
│   ├── __init__.py                      # __version__ from package metadata
│   ├── py.typed
│   ├── config.py                        # Settings, get_settings()
│   ├── domain/__init__.py               # docstring only
│   ├── service_layer/__init__.py        # docstring only
│   ├── adapters/__init__.py             # docstring only
│   └── entrypoints/
│       ├── __init__.py
│       └── api/
│           ├── __init__.py
│           ├── app.py                   # create_app()
│           ├── schemas.py               # HealthResponse
│           └── routes/
│               ├── __init__.py
│               └── health.py            # GET /health
├── tests/
│   ├── conftest.py                      # settings + client fixtures
│   ├── unit/
│   │   ├── test_config.py
│   │   └── entrypoints/test_health.py
│   └── integration/.gitkeep             # filled when PostgreSQL arrives
├── .gitignore
├── .python-version                      # 3.12
├── Makefile
├── pyproject.toml
├── uv.lock
└── README.md
```

Notes:

- `tests/` has no `__init__.py` files. pytest runs with `--import-mode=importlib`, so test modules with the same name in different folders don't clash. This is the setup pytest recommends.
- No `bootstrap.py`, `views.py` or adapter modules yet (Requirement 2.4). They arrive with the features that need them.

---

## 3. Architecture

### 3.1 Package dependencies

```mermaid
flowchart TD
    subgraph entrypoints["entrypoints (FastAPI, later CLI and worker)"]
        app["api/app.py"]
        health["api/routes/health.py"]
        schemas["api/schemas.py"]
    end
    subgraph middle[" "]
        direction LR
        sl["service_layer"]
        ad["adapters"]
    end
    domain["domain"]
    config["config.py"]

    app --> health
    health --> schemas
    app --> config
    entrypoints -.allowed.-> sl
    entrypoints -.allowed.-> ad
    sl -.allowed.-> domain
    ad -.allowed.-> domain
    sl -.forbidden.-x ad
    domain -.forbidden.-x fw["fastapi · pydantic · sqlalchemy · httpx"]
```

`config.py` sits outside the layers. Only entrypoints (and later `bootstrap.py`) read it, so the inner layers get their settings passed in rather than reading the environment themselves.

### 3.2 Enforcing the layers (import-linter)

The contracts go in `pyproject.toml`:

```toml
[tool.importlinter]
root_package = "river_levels"
include_external_packages = true   # needed to forbid third-party imports

[[tool.importlinter.contracts]]
name = "Layered architecture"
type = "layers"
layers = [
    "river_levels.entrypoints",
    "river_levels.service_layer | river_levels.adapters",
    "river_levels.domain",
]

[[tool.importlinter.contracts]]
name = "Domain is framework-free"
type = "forbidden"
source_modules = ["river_levels.domain"]
forbidden_modules = [
    "fastapi", "pydantic", "pydantic_settings", "sqlalchemy", "httpx",
    "river_levels.config",
]
```

- In a layers contract, a higher layer may import a lower one but not the reverse. That covers Requirements 6.3 and 6.4.
- The `|` means `service_layer` and `adapters` are *independent* siblings: neither may import the other. The service layer reaches adapters only through abstract ports, which arrive in the domain model feature.
- The forbidden contract covers Requirement 6.2. `include_external_packages` lets it name third-party packages. It may need packages that aren't installed yet, such as `sqlalchemy` and `httpx`. If import-linter rejects those, they move into the contract when the packages are added. **tasks.md will include a step to check this.**

### 3.3 Request flow for `/health`

```mermaid
sequenceDiagram
    participant C as Client (React / curl)
    participant U as Uvicorn
    participant A as FastAPI app
    participant H as health route
    C->>U: GET /health
    U->>A: ASGI request (CORS middleware applied)
    A->>H: health()
    H-->>A: HealthResponse(status="ok", version, environment)
    A-->>C: 200 application/json
```

---

## 4. Components and interfaces

### 4.1 `river_levels/__init__.py`

```python
from importlib.metadata import version

__version__ = version("river-levels")
```

The version is read from the installed package metadata, which comes from `[project].version` in `pyproject.toml`. There is one place to change it (Requirement 4.2).

### 4.2 `config.py`

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RIVER_LEVELS_", env_file=".env", extra="ignore")

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: list[str] = ["http://localhost:5173"]   # Vite dev server default

@lru_cache
def get_settings() -> Settings: ...
```

- Requirement 3.2: `RIVER_LEVELS_LOG_LEVEL=DEBUG` overrides `log_level`.
- `cors_origins` is a list, so pydantic-settings expects JSON in the environment, for example `RIVER_LEVELS_CORS_ORIGINS='["https://example.com"]'`. The README will document this.
- An optional `.env` file is read for local convenience and listed in `.gitignore`. A committed `.env.example` shows the available variables.
- Requirement 3.4: a bad value raises pydantic's `ValidationError`, which names the field, when `get_settings()` is first called at app startup.

If you're using a different port for the React dev server, the default can change. 5173 is Vite's default.

### 4.3 `entrypoints/api/app.py`

```python
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)
    app = FastAPI(title="River Levels API", version=__version__)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["GET"], allow_headers=["*"])
    app.include_router(health.router)
    return app
```

- It is a factory, not a module-level `app` (Requirement 4.5). Tests pass their own `Settings`. Uvicorn runs it with `--factory`.
- CORS allows only `GET` for now, since there are no write endpoints. That gets widened when write endpoints arrive.
- Logging uses the standard library for now. structlog is planned for the hardening phase.
- `/docs` and `/openapi.json` come with FastAPI by default (Requirement 4.4).

### 4.4 `entrypoints/api/schemas.py` and `routes/health.py`

```python
class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    environment: str

router = APIRouter(tags=["health"])

@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse: ...
```

`/health` sits at the root, not under `/api/v1`. It is an operational endpoint rather than part of the versioned API, as the overview describes. The readiness check (`/health/ready`) waits until there is a database to check.

---

## 5. Tooling configuration (`pyproject.toml`)

### 5.1 Project and dependencies

```toml
[project]
name = "river-levels"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["fastapi", "uvicorn[standard]", "pydantic-settings"]

[dependency-groups]
dev = ["ruff", "mypy", "pytest", "pytest-cov", "import-linter", "httpx"]

[build-system]
requires = ["uv_build>=0.13,<0.14"]
build-backend = "uv_build"
```

- uv's own build backend handles the `src/` layout without extra configuration.
- Dependency versions get lower bounds set to whatever is current when they are added (`uv add`), and `uv.lock` pins the exact versions (Requirement 1.2).
- `httpx` is a dev dependency only because FastAPI's `TestClient` needs it. It becomes a runtime dependency when ingestion arrives.

### 5.2 Ruff

```toml
[tool.ruff]
target-version = "py312"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "UP", "N", "SIM", "RUF", "S", "PT", "TID", "ANN"]
ignore = ["ANN401"]                         # reconsider if Any becomes common

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]                       # assert is how pytest works

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"
```

These rules go well beyond the default set but avoid the noisiest ones. Requirement 5.6 rules out blanket ignores, so the only exceptions are the two scoped ones shown, each with a comment saying why.

### 5.3 mypy

```toml
[tool.mypy]
strict = true
python_version = "3.12"
plugins = ["pydantic.mypy"]
files = ["src", "tests"]

[tool.pydantic-mypy]
init_forbid_extra = true
init_typed = true
warn_required_dynamic_aliases = true
```

### 5.4 pytest and coverage

```toml
[tool.pytest.ini_options]
addopts = ["--import-mode=importlib", "--strict-markers", "--strict-config", "-ra"]
testpaths = ["tests"]
markers = ["integration: needs external services such as PostgreSQL"]
filterwarnings = ["error"]

[tool.coverage.run]
source = ["river_levels"]
branch = true

[tool.coverage.report]
fail_under = 90
show_missing = true
skip_covered = true
```

- `filterwarnings = error` turns deprecation warnings into failures. That keeps the dependencies current and makes "no warnings" (Requirement 5.6) something that is checked. If a third-party warning can't be fixed, it gets a narrow, commented filter rather than being switched off globally.
- The coverage floor is 90%. The skeleton will be close to 100%, and later features can review the number.

---

## 6. Makefile

```make
.PHONY: install lint format typecheck arch test check run

install:   ; uv sync
lint:      ; uv run ruff check src tests && uv run ruff format --check src tests
format:    ; uv run ruff check --fix src tests && uv run ruff format src tests
typecheck: ; uv run mypy
arch:      ; uv run lint-imports
test:      ; uv run pytest --cov --cov-report=term-missing
check: lint typecheck arch test
run:       ; uv run uvicorn river_levels.entrypoints.api.app:create_app --factory --reload
```

- `check` runs every gate in the same order as CI (Requirements 5.4 and 6.6).
- Each target exits non-zero on failure because each tool does (Requirement 5.5).
- `arch` is a separate target so it gets its own CI step.

---

## 7. Continuous integration

```mermaid
flowchart LR
    T["push / pull_request"] --> S["checkout · setup-uv (cache) · uv sync --locked"]
    S --> L["make lint"] --> Y["make typecheck"] --> A["make arch"] --> P["make test"]
```

`.github/workflows/ci.yml` outline:

```yaml
name: CI
on:
  push:
  pull_request:
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
jobs:
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: astral-sh/setup-uv@v7
        with:
          enable-cache: true
          python-version: "3.12"
      - run: uv sync --locked
      - name: Lint and format
        run: make lint
      - name: Type check
        run: make typecheck
      - name: Architecture contracts
        run: make arch
      - name: Tests
        run: make test
```

| Requirement | How it is met |
|---|---|
| 7.1 Runs on push and PR | `on: push, pull_request` |
| 7.2 Locked install | `uv sync --locked` fails if `uv.lock` doesn't match `pyproject.toml` |
| 7.3 Named steps | One step per gate |
| 7.4 Shows which step failed | Steps run in sequence and the job stops at the first failure |
| 7.5 Caching | `setup-uv` with `enable-cache` |
| 7.6 Cancel superseded runs | `concurrency` with `cancel-in-progress` |
| 7.7 Badge | README links `actions/workflows/ci.yml/badge.svg` |

- `permissions: contents: read` gives the workflow the least access it needs.
- Action versions will be the current major versions when the work is done. Pinning to commit SHAs is a hardening-phase item.
- One job rather than several parallel ones: the checks take seconds, and one job avoids running the install four times. It can be split later if the suite gets slow.
- On a pull request from a branch in the same repo, the workflow runs twice, once for `push` and once for `pull_request`. If that gets noisy, `push` can be limited to `main`.

### Optional: pre-commit (Requirement 7.8)

If you choose to include it, `.pre-commit-config.yaml` runs the `ruff-pre-commit` hooks (lint with `--fix`, then format) and mypy through a local `uv run mypy` hook. Using the local hook means mypy sees the same environment as `make typecheck`.

---

## 8. Error handling

The skeleton has little that can fail, but these cases are designed for:

| Situation | Behaviour |
|---|---|
| Invalid environment variable | `get_settings()` raises `ValidationError` naming the field. The app fails at startup, not on the first request. |
| Unknown route | FastAPI's default JSON 404 |
| Request from an origin not in the allowed list | The browser blocks it because no CORS headers are returned. The server still responds to non-browser clients. |
| `uv.lock` out of date in CI | `uv sync --locked` fails with uv's message |
| A layer rule is broken | `lint-imports` names the contract and the import chain |

RFC 9457 Problem Details responses, as described in the overview, arrive with the first domain errors in the read-API feature. Adding them now would be a handler with nothing to handle.

---

## 9. Testing strategy

| Test | Location | Checks | Requirement |
|---|---|---|---|
| Health returns 200 with `status`, `version`, `environment` | `tests/unit/entrypoints/test_health.py` | Response status, body and that `version == river_levels.__version__` | 4.1, 4.2 |
| OpenAPI includes `/health` with the `HealthResponse` schema | same | `/openapi.json` content | 4.3, 4.4 |
| CORS allows a configured origin and ignores another | same | `access-control-allow-origin` header on a request with an `Origin` header | 4.7 |
| Defaults load with no environment variables | `tests/unit/test_config.py` | Field values | 3.3 |
| Environment variable overrides a setting | same | `monkeypatch.setenv` then a new `Settings()` | 3.2 |
| Invalid value raises `ValidationError` naming the field | same | Exception content | 3.4 |

Fixtures in `tests/conftest.py`:

```python
@pytest.fixture
def settings() -> Settings:
    return Settings(environment="test", cors_origins=["http://allowed.test"])

@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c
```

- The health tests sit under `unit/` because they run in-process with no external services. `integration/` is for tests that need PostgreSQL, and those use the `integration` marker so they can run or be skipped as a group.
- Tests build `Settings` directly rather than going through the cached `get_settings()`, so tests can't affect each other through the environment or the cache.
- The tooling gates are themselves the tests for Requirements 1, 5, 6 and 7. They are checked by running them locally and on the first CI run. Requirement 6.5 (a broken contract fails with a clear message) gets a one-off manual check: add a forbidden import, confirm `make arch` fails, then remove it. It's recorded in tasks.md rather than as a permanent test.

---

## 10. README outline

1. Title, CI badge, two-sentence purpose, link to `docs/OVERVIEW.md`
2. Prerequisites: uv (it installs Python 3.12 itself)
3. Quick start: `make install`, `make run`, open `http://localhost:8000/docs`
4. Commands: a table of the Makefile targets
5. Configuration: the `RIVER_LEVELS_*` variables and the JSON format for lists
6. Project layout: a short tree with one line per layer
7. Roadmap status: phases 0 to 5 with checkboxes
8. A note that the project is developed with AI assistance

---

## 11. Risks and trade-offs

| Item | Trade-off |
|---|---|
| Strict Ruff, mypy and warnings-as-errors | Makes dependency upgrades a little more work, but it keeps the quality bar high from the first commit. |
| A `forbidden` contract naming packages that aren't installed yet | May not be supported. The fallback is in §3.2. |
| One CI job | Simple and fast now. Split it if test time grows. |
| Settings read a local `.env` file for convenience | A `.env` with real secrets must never be committed. `.gitignore` covers it, and `.env.example` holds placeholders only. |
