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

# Research from the screen (#66, #90) reads scanned KAP reports with OCR: Tesseract with Turkish,
# and pdftoppm (poppler-utils) to turn their pages into images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-tur poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system app && useradd --system --gid app --no-create-home app

# The code's repo root is / here (scripts.ingest_corpus.ROOT): /data/corpus.csv, /data/raw and
# /backend/tests/recorded are mounted read-only by compose. KAP's answers are cached in
# /data/kap_cache, a volume; made here so the volume starts out owned by app.
RUN mkdir -p /data/kap_cache && chown app:app /data/kap_cache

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
