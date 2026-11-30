"""FastAPI entry point. Run locally with `uv run uvicorn app.main:app --reload`."""

from fastapi import FastAPI

from app import corrections, documents, extractions

app = FastAPI(title="Fund Research & Exposure Platform")
app.include_router(documents.router)
app.include_router(extractions.router)
app.include_router(corrections.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for Docker, CI smoke tests and the deploy check."""
    return {"status": "ok"}
