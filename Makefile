.PHONY: install hooks lint format typecheck arch test check run

install:
	uv sync

hooks:
	uv run pre-commit install

lint:
	uv run ruff check src tests
	uv run ruff format --check src tests

format:
	uv run ruff check --fix src tests
	uv run ruff format src tests

typecheck:
	uv run mypy

arch:
	uv run lint-imports

test:
	uv run pytest --cov --cov-report=term-missing

check: lint typecheck arch test

run:
	uv run uvicorn river_levels.entrypoints.api.app:create_app --factory --reload
