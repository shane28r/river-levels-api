# The API's image. How to build and run it is in the README, under "Docker image".

# --- Build: install the locked runtime dependencies, then the API itself, into /app/.venv.
FROM python:3.12-slim-trixie AS build

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

# Compile to bytecode for a faster start, and use this image's Python, never a downloaded one.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, so that a change to the code alone reuses this layer.
# --locked fails the build if uv.lock is out of date.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# The package build reads the README.
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# --- Run: only the finished virtual environment. No uv, source folder or tests.
FROM python:3.12-slim-trixie

RUN useradd --system --no-create-home --uid 10001 app

WORKDIR /app
COPY --from=build /app/.venv ./.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

USER app
EXPOSE 8000

# Started directly, not through a shell, so that Uvicorn gets the stop signal and shuts down
# cleanly.
CMD ["uvicorn", "river_levels.entrypoints.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

# Last, so that a new version doesn't rebuild the layers above.
ARG BUILD_VERSION=""
ARG COMMIT=""
ENV RIVER_LEVELS_BUILD_VERSION=$BUILD_VERSION
LABEL org.opencontainers.image.version=$BUILD_VERSION \
      org.opencontainers.image.revision=$COMMIT \
      org.opencontainers.image.source="https://github.com/shane28r/river-levels-api"
