# Implementation Plan: Project Skeleton and Minimal CI

**Feature:** `project-skeleton`
**Stage:** 3 of 3 (Implementation Planning). Approved 2026-12-17; all tasks including optional ones implemented.
**Inputs:** [`requirements.md`](requirements.md), [`design.md`](design.md), both approved 2026-12-17

Tasks marked with `*` are optional. Each task says which requirements it covers (`R4.2` means Requirement 4, criterion 2) and which tasks must be done first. Nothing is committed or pushed until you say so.

---

## Tasks

- [x] **1. Initialise the uv project**
  - Create `pyproject.toml` with `uv init --package`, then set `name = "river-levels"`, `version = "0.1.0"`, `requires-python = ">=3.12"` and the `uv_build` backend.
  - Add `.python-version` set to `3.12`.
  - Add `.gitignore` covering `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `.coverage`, `htmlcov/` and `.env`.
  - Remove anything `uv init` generates that the design doesn't need, such as the sample `main` script entry.
  - _Requirements: R1.3, R1.4_
  - _Depends on: none_

- [x] **2. Add dependencies and lock them**
  - Runtime: `uv add fastapi "uvicorn[standard]" pydantic-settings`
  - Dev: `uv add --dev ruff mypy pytest pytest-cov import-linter httpx`
  - Confirm `uv sync` creates a Python 3.12 environment from scratch, and that `uv.lock` is created.
  - _Requirements: R1.1, R1.2, R1.5_
  - _Depends on: 1_

- [x] **3. Create the package and layer structure**
  - `src/river_levels/__init__.py` with `__version__` read from the package metadata.
  - `py.typed` marker.
  - `domain/`, `service_layer/`, `adapters/` and `entrypoints/api/routes/`, each containing an `__init__.py` with a one-line docstring stating its responsibility.
  - `tests/unit/`, `tests/unit/entrypoints/`, `tests/integration/.gitkeep` and an empty `tests/conftest.py`.
  - Don't add placeholder modules for later features.
  - _Requirements: R2.1, R2.2, R2.3, R2.4, R4.2_
  - _Depends on: 1_

- [x] **4. Configure Ruff, mypy, pytest and coverage**
  - Add the `[tool.ruff]`, `[tool.mypy]`, `[tool.pydantic-mypy]`, `[tool.pytest.ini_options]` and `[tool.coverage.*]` sections exactly as in design §5.2 to §5.4.
  - Run `ruff check` and `mypy` on the empty package to confirm the configuration loads.
  - _Requirements: R5.1, R5.2, R5.3, R5.6_
  - _Depends on: 2, 3_

- [x] **5. Add the Makefile**
  - Targets: `install`, `lint`, `format`, `typecheck`, `arch`, `test`, `check` and `run`, as in design §6.
  - Confirm that a failing tool makes the target exit non-zero.
  - _Requirements: R5.4, R5.5, R6.6_
  - _Depends on: 4_

- [x] **6. Implement settings**
  - `config.py` with `Settings` (`environment`, `log_level`, `cors_origins`, the `RIVER_LEVELS_` prefix and an optional `.env`) and a cached `get_settings()`.
  - Add `.env.example` listing each variable with a safe example value, including the JSON format for `cors_origins`.
  - _Requirements: R3.1, R3.2, R3.3, R3.4, R3.5_
  - _Depends on: 3, 4_

- [x] **6.1 Unit tests for settings***
  - `tests/unit/test_config.py`: the defaults with no environment variables set, an override through `monkeypatch.setenv`, and that an invalid `log_level` raises `ValidationError` naming the field.
  - _Requirements: R3.2, R3.3, R3.4_
  - _Depends on: 6_

- [x] **7. Implement the FastAPI app and `/health`**
  - `entrypoints/api/schemas.py` containing `HealthResponse`.
  - `entrypoints/api/routes/health.py` containing `GET /health`, which returns status, version and environment.
  - `entrypoints/api/app.py` containing `create_app(settings)`: logging level, title and version, the settings stored on `app.state`, CORS middleware for the configured origins allowing `GET` only, and the health router.
  - Check by hand: `make run`, then confirm `curl localhost:8000/health` and `/docs` both work.
  - _Requirements: R4.1, R4.2, R4.3, R4.4, R4.5, R4.6, R4.7_
  - _Depends on: 6_

- [x] **7.1 Tests for the API***
  - `tests/conftest.py`: `settings` and `client` fixtures (design §9).
  - `tests/unit/entrypoints/test_health.py`:
    - `/health` returns 200 and the expected body, with `version == river_levels.__version__`.
    - `/openapi.json` includes `/health` and the `HealthResponse` schema.
    - A configured origin receives `access-control-allow-origin`, and an origin that isn't configured doesn't.
  - _Requirements: R4.1, R4.2, R4.3, R4.4, R4.7_
  - _Depends on: 7_

- [x] **8. Add the import-linter contracts**
  - Add `[tool.importlinter]` with the layers contract and the "domain is framework-free" forbidden contract (design §3.2).
  - Check the risk noted in the design: if import-linter rejects forbidden packages that aren't installed yet (`sqlalchemy`), drop them from the list and add a `TODO` comment for the feature that installs them.
  - Run `make arch` and confirm both contracts pass.
  - _Requirements: R6.1, R6.2, R6.3, R6.4, R6.6_
  - _Depends on: 3, 5_

- [x] **8.1 Confirm a broken contract is caught***
  - Temporarily add `import fastapi` to `domain/__init__.py`, confirm `make arch` fails and names the import, then revert. This is a one-off manual check, not committed.
  - _Requirements: R6.5_
  - _Depends on: 8_

- [x] **9. Make every check pass locally**
  - Run `make format` and then `make check`. Fix any findings in the code rather than adding ignores, apart from the two scoped exceptions in the design.
  - Confirm coverage is at least 90% and that pytest reports no warnings.
  - _Requirements: R5.5, R5.6_
  - _Depends on: 5, 6, 7, 8 (and 6.1, 7.1 if done)_

- [x] **10. Add the GitHub Actions workflow**
  - `.github/workflows/ci.yml` as in design §7: triggers on `push` and `pull_request`, `permissions: contents: read`, concurrency with `cancel-in-progress`, `setup-uv` with caching and Python 3.12, `uv sync --locked`, then one named step each for `make lint`, `make typecheck`, `make arch` and `make test`.
  - Use the current major versions of `actions/checkout` and `astral-sh/setup-uv`, checked when this task is done.
  - _Requirements: R7.1, R7.2, R7.3, R7.4, R7.5, R7.6_
  - _Depends on: 9_

- [x] **11. Write the README**
  - Follow the outline in design §10: the CI badge, purpose and link to the overview, prerequisites, quick start, a commands table, configuration, layout, roadmap status and the AI-assistance note.
  - The badge URL needs the GitHub owner and repository name. These will be confirmed with you.
  - _Requirements: R7.7, R8.1, R8.2, R8.3, R8.4_
  - _Depends on: 5, 10_

- [x] **12. Pre-commit hooks***
  - Add `.pre-commit-config.yaml` with the `ruff-pre-commit` lint (`--fix`) and format hooks, plus a local `uv run mypy` hook.
  - Add `pre-commit` as a dev dependency and a `make hooks` target that installs the hooks. Mention it in the README.
  - _Requirements: R7.8_
  - _Depends on: 9_

- [ ] **13. Final review**
  - Run `make check` once more from a clean `uv sync --locked`.
  - Walk through every acceptance criterion in `requirements.md` and note how each one is met. Anything not met is fixed or reported back to you.
  - Show you the full diff and the files that would be committed. **No commit or push until you say so.**
  - Once you push, confirm the first CI run is green, then suggest turning on branch protection.
  - _Requirements: all_
  - _Depends on: 1–11 (and the optional tasks you chose)_

---

## Dependency graph

```mermaid
flowchart TD
    T1[1 uv project] --> T2[2 dependencies]
    T1 --> T3[3 package structure]
    T2 --> T4[4 tool config]
    T3 --> T4
    T4 --> T5[5 Makefile]
    T3 --> T6[6 settings]
    T4 --> T6
    T6 --> T61[6.1 settings tests*]
    T6 --> T7[7 app and /health]
    T7 --> T71[7.1 API tests*]
    T3 --> T8[8 import-linter]
    T5 --> T8
    T8 --> T81[8.1 broken contract check*]
    T5 --> T9[9 all checks green]
    T6 --> T9
    T7 --> T9
    T8 --> T9
    T61 -.-> T9
    T71 -.-> T9
    T9 --> T10[10 CI workflow]
    T10 --> T11[11 README]
    T9 --> T12[12 pre-commit*]
    T11 --> T13[13 final review]
    T12 -.-> T13
```

## Requirements coverage

| Requirement | Tasks |
|---|---|
| R1 Reproducible setup | 1, 2 |
| R2 Package structure | 3 |
| R3 Configuration | 6, 6.1* |
| R4 Health endpoint | 7, 7.1* |
| R5 Quality checks | 4, 5, 9 |
| R6 Layer boundaries | 5, 8, 8.1* |
| R7 Continuous integration | 10, 11, 12* |
| R8 Documentation | 11 |

## Notes on the optional tasks

Your process marks unit tests as optional, so 6.1 and 7.1 are starred. I recommend doing both. Without them the skeleton has no tests, so the 90% coverage floor in the design would fail and CI would have nothing to run. If you skip them, the coverage floor needs to come out of task 4.

## Implementation notes (deviations from the design)

- **`httpx2` instead of `httpx` for tests.** The current Starlette release deprecates `httpx` in its `TestClient` and asks for `httpx2`. With warnings treated as errors, the tests failed until the dev dependency was switched. `httpx2` is also added to the domain's forbidden imports. The choice of HTTP client for ingestion is reopened in the ingestion feature.
- **mypy `explicit_package_bases`.** With no `__init__.py` in `tests/`, mypy needs `mypy_path = ["src", "."]` and `explicit_package_bases = true` so test modules resolve without name clashes.
- **Shared test values are fixtures.** The allowed CORS origin is an `allowed_origin` fixture rather than a constant imported from `conftest.py`.
- **Action versions.** `actions/checkout@v7` and `astral-sh/setup-uv@v10`, the current majors on 2026-12-17. The `ruff-pre-commit` hook is pinned to v0.17.7, matching the locked Ruff.
- **The forbidden contract accepted packages that are not installed** (`sqlalchemy`), so the fallback in task 8 was not needed.
