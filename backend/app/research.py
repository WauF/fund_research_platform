"""Research a fund from the screen (#88): start research_fund in the background, follow it, read it.

POST /funds/{code}/research starts a job; GET /research/{id} shows its progress and, when it is
done, each fund's outcome. The chain itself is research.chain.research_fund, the same as
scripts.research_fund runs in a terminal. Only one research runs at a time (research_lock, and one
active job), because KAP is asked at a fixed pace (decision 0015).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi import Path as PathParam
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from extraction.llm import LLMClient
from research.chain import KnownFile, Outcome, Research, Step, research_fund, research_lock
from storage import research_jobs
from storage.db import get_engine, get_session
from storage.models import JobState, ResearchJob
from storage.objects import ObjectStore, get_object_store

LOGGER = logging.getLogger(__name__)
router = APIRouter(tags=["research"])
SessionDep = Annotated[Session, Depends(get_session)]
FundCode = Annotated[str, PathParam(pattern=r"^[A-Z0-9]{2,6}$")]
BUSY = "another research is running (from the screen or a terminal); start this one when it is done"


class ResearchProgress(BaseModel):
    fund_code: str
    stage: str  # listing | downloading | extracting
    at: datetime


class ResearchStep(BaseModel):
    """What happened to one fund of the tree (research.chain.Step)."""

    fund_code: str
    weight: float  # share of the root on its largest path, what the cut-off applies to
    outcome: Outcome
    detail: str
    period_end: date | None
    published_at: datetime | None
    kap_url: str | None
    document_id: int | None
    extraction_run_id: str | None
    new: bool


class ResearchResult(BaseModel):
    reference_date: date | None
    steps: list[ResearchStep]
    below_cutoff: dict[str, float]  # fund -> its largest path, under the look-through cut-off
    refused: str | None  # KAP refused us: the funds after it were not fetched
    requests: int


class ResearchJobOut(BaseModel):
    """result is set while the job runs too: the steps done so far, heaviest fund first (#89)."""

    id: int
    fund_code: str
    as_of: date | None
    state: JobState
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    progress: list[ResearchProgress]
    result: ResearchResult | None


def step_json(step: Step) -> dict[str, Any]:
    """One fund's step as it is stored on the job (and served as ResearchStep)."""
    report = step.report
    return {
        "fund_code": step.fund_code,
        "weight": step.weight,
        "outcome": step.outcome.value,
        "detail": step.detail,
        "period_end": report.period_end.isoformat() if report else None,
        "published_at": report.published_at.isoformat() if report else None,
        "kap_url": report.url if report else None,
        "document_id": step.document_id,
        "extraction_run_id": step.run_id,
        "new": step.new,
    }


def result_json(research: Research) -> dict[str, Any]:
    """The Research as it is stored on the job (and served as ResearchResult)."""
    return {
        "reference_date": research.reference_date.isoformat() if research.reference_date else None,
        "steps": [step_json(step) for step in research.steps],
        "below_cutoff": dict(sorted(research.below_cutoff.items(), key=lambda kv: -kv[1])),
        "refused": research.refused,
        "requests": research.requests,
    }


def job_out(job: ResearchJob) -> ResearchJobOut:
    return ResearchJobOut.model_validate(job, from_attributes=True)


@dataclass
class ResearchRunner:
    """Runs one job to its end. Built per request by get_research_runner; tests give their own."""

    sessions: sessionmaker[Session]
    store: ObjectStore
    kap: Callable[[], Any]  # a research.kap.KapClient, or a fake with the same methods
    llm: Callable[[], LLMClient | None]
    recordings: Callable[[], Iterable[dict]]
    known_files: Callable[[], Mapping[str, KnownFile]]
    llm_log: Path | None = None

    def __call__(self, job_id: int) -> None:
        with self.sessions() as session:
            job = research_jobs.get_job(session, job_id)
            if job is None:
                return
            fund_code, as_of = job.fund_code, job.as_of
            research_jobs.mark_running(session, job_id)

        def progress(code: str, stage: str) -> None:
            with self.sessions() as session:
                research_jobs.add_progress(session, job_id, code, stage)

        done: list[dict[str, Any]] = []

        def on_step(step: Step) -> None:
            """Each fund's outcome as soon as it is known, heaviest first (#89)."""
            done.append(step_json(step))
            reference = done[0]["period_end"] if done[0]["fund_code"] == fund_code else None
            partial = {
                "reference_date": reference,
                "steps": list(done),
                "below_cutoff": {},
                "refused": None,
                "requests": 0,
            }
            with self.sessions() as session:
                research_jobs.save_partial(session, job_id, partial)

        try:
            llm = self.llm()
            with research_lock(self.sessions.kw["bind"]) as free:
                if not free:
                    with self.sessions() as session:
                        research_jobs.fail(session, job_id, BUSY)
                    return
                with self.sessions() as session:
                    research = research_fund(
                        session,
                        self.store,
                        self.kap(),
                        fund_code,
                        as_of=as_of,
                        llm=llm,
                        recordings=self.recordings(),
                        known_files=self.known_files(),
                        llm_log=self.llm_log,
                        progress=progress,
                        on_step=on_step,
                    )
        except Exception as exc:  # the job must end, whatever went wrong
            LOGGER.exception("research job %s failed", job_id)
            with self.sessions() as session:
                research_jobs.fail(session, job_id, f"{type(exc).__name__}: {exc}")
            return
        with self.sessions() as session:
            if research.reference_date is None and research.refused:
                research_jobs.fail(session, job_id, research.refused, result_json(research))
            else:
                research_jobs.finish(session, job_id, result_json(research))


def get_research_runner() -> ResearchRunner:
    """The real chain: KAP over HTTP, the configured LLM, the repo's corpus and recordings."""
    from extraction.llm_client import OpenAICompatibleClient
    from research.kap import KapClient
    from scripts.ingest_corpus import read_recordings
    from scripts.research_fund import corpus_files

    settings = get_settings()
    cache = Path(settings.research_cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    return ResearchRunner(
        sessions=sessionmaker(get_engine()),
        store=get_object_store(),
        kap=lambda: KapClient(cache, delay=settings.research_delay),
        llm=OpenAICompatibleClient.if_configured,
        recordings=read_recordings,
        known_files=corpus_files,
        llm_log=cache / "llm_runs.jsonl",
    )


@router.post(
    "/funds/{fund_code}/research",
    response_model=ResearchJobOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        status.HTTP_200_OK: {"description": "The same research is already queued or running"},
        status.HTTP_409_CONFLICT: {"description": "Another research is queued or running"},
    },
)
def start_research(
    fund_code: FundCode,
    session: SessionDep,
    background: BackgroundTasks,
    response: Response,
    runner: Annotated[ResearchRunner, Depends(get_research_runner)],
    as_of: Annotated[
        date | None,
        Query(description="Research the root report closest to this date (default: the newest)"),
    ] = None,
) -> ResearchJobOut:
    """Start researching a fund: find its report on KAP, extract it and follow its sub-funds."""
    job, created = research_jobs.create_job(session, fund_code, as_of)
    if not created:
        if (job.fund_code, job.as_of) != (fund_code, as_of):
            when = f" at {job.as_of}" if job.as_of else ""
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"research {job.id} for {job.fund_code}{when} is {job.state.value}; "
                "only one research runs at a time",
            )
        response.status_code = status.HTTP_200_OK
        return job_out(job)
    background.add_task(runner, job.id)
    return job_out(job)


@router.get("/research/{job_id}", response_model=ResearchJobOut)
def get_research(job_id: int, session: SessionDep) -> ResearchJobOut:
    job = research_jobs.get_job(session, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"research {job_id} not found")
    return job_out(job)


@router.get("/research", response_model=list[ResearchJobOut])
def list_research(
    session: SessionDep,
    fund_code: Annotated[str | None, Query(pattern=r"^[A-Z0-9]{2,6}$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ResearchJobOut]:
    """The latest researches, newest first; only one fund's with fund_code."""
    return [job_out(job) for job in research_jobs.list_jobs(session, fund_code, limit)]
