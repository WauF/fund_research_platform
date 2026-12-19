"""FastAPI entry point. Run locally with `uv run uvicorn app.main:app --reload`."""

from fastapi import FastAPI

from app import corrections, documents, extractions, funds, snapshots
from app.config import get_settings

app = FastAPI(title="Fund Research & Exposure Platform")
app.include_router(documents.router)
app.include_router(extractions.router)
app.include_router(corrections.router)
app.include_router(funds.router)
app.include_router(snapshots.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for Docker, CI smoke tests and the deploy check.

    version is the image's build version, so the deploy check can tell which release is running.
    """
    return {"status": "ok", "version": get_settings().build_version}
