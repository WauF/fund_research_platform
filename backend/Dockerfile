# FastAPI backend image. Built by docker-compose.yml and CI; multi-arch (amd64 for CI, arm64 for
# the Oracle Ampere VM). Dependencies come only from uv.lock, so builds are reproducible.

# --- Build stage: resolve the locked environment into /app/.venv ---
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Dependencies first so code-only changes reuse this layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

COPY . .

# --- Runtime stage: no uv, no build tools, non-root ---
FROM python:3.12-slim

RUN groupadd --system app && useradd --system --gid app --no-create-home app

WORKDIR /app
COPY --from=builder --chown=app:app /app /app

# The release version (v0.1.0) or sha-<commit>, set by release.yml; GET /health reports it.
ARG BUILD_VERSION=dev
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    BUILD_VERSION=$BUILD_VERSION

USER app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
