.PHONY: install hooks lint format typecheck arch test test-integration cov-domain check run

install:
	uv sync

hooks:
	uv run pre-commit install

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:
	uv run ruff check --fix src tests scripts
	uv run ruff format src tests scripts

typecheck:
	uv run mypy

arch:
	uv run lint-imports

# Tests that need no services. Integration tests run in their own target and CI job.
test:
	uv run pytest -m "not integration" --cov --cov-report=term-missing

# Needs RIVER_LEVELS_TEST_DATABASE_URL pointing at a PostgreSQL server (see README).
test-integration:
	uv run pytest -m integration

# The domain is pure logic, so it must be fully covered. Reads the data that `test` wrote.
cov-domain:
	uv run coverage report --include="src/river_levels/domain/*" --fail-under=100

check: lint typecheck arch test cov-domain

run:
	uv run uvicorn river_levels.entrypoints.api.app:create_app --factory --reload
