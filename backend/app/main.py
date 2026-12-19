"""FastAPI entry point. Run locally with `uv run uvicorn app.main:app --reload`."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app import corrections, documents, extractions, funds, research
from app.config import get_settings
from storage import research_jobs
from storage.db import get_engine

LOGGER = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """A research job left running belongs to a process that is gone: say so (#88)."""
    try:
        with sessionmaker(get_engine())() as session:
            if count := research_jobs.fail_interrupted(session):
                LOGGER.warning("%d research job(s) were interrupted by a restart", count)
    except SQLAlchemyError:
        LOGGER.exception("could not check for interrupted research jobs")
    yield


app = FastAPI(title="Fund Research & Exposure Platform", lifespan=lifespan)
app.include_router(documents.router)
app.include_router(extractions.router)
app.include_router(corrections.router)
app.include_router(funds.router)
app.include_router(research.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for Docker, CI smoke tests and the deploy check.

    version is the image's build version, so the deploy check can tell which release is running.
    """
    return {"status": "ok", "version": get_settings().build_version}
