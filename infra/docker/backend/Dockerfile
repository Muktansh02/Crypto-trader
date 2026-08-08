# syntax=docker/dockerfile:1

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /uvx /usr/local/bin/
WORKDIR /app
RUN groupadd --system app && useradd --system --gid app --create-home app

# --- deps: install dependencies into .venv, cached separately from app code ---
FROM base AS deps
COPY backend/pyproject.toml backend/README.md ./
RUN uv venv .venv
ENV PATH="/app/.venv/bin:${PATH}"

# --- development: hot-reload, dev dependencies included, source mounted at runtime ---
FROM deps AS development
COPY --chown=app:app backend/ .
RUN uv pip install -e ".[dev]" && mkdir -p logs && chown app:app logs
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# --- build: install only runtime dependencies + app code, no dev tooling ---
FROM deps AS build
COPY backend/ .
RUN uv pip install .

# --- production: minimal runtime image ---
FROM base AS production
ENV PATH="/app/.venv/bin:${PATH}"
COPY --from=build --chown=app:app /app /app
RUN mkdir -p logs && chown app:app logs
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
