"""Research jobs started from the screen (#88): one row per job, updated as it runs.

Only one job is queued or running at a time: research_fund asks KAP at a fixed pace (decision 0015),
and two at once would also extract the same documents twice. Each change commits at once, so the
screen sees progress while the research's own session is still working.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from storage.models import JobState, ResearchJob

ACTIVE = (JobState.QUEUED, JobState.RUNNING)
INTERRUPTED = "the API stopped while this research was running; start it again to resume"


def _now() -> datetime:
    return datetime.now(UTC)


def active_job(session: Session) -> ResearchJob | None:
    """The job that is queued or running, if any."""
    query = select(ResearchJob).where(ResearchJob.state.in_(ACTIVE)).order_by(ResearchJob.id)
    return session.scalars(query).first()


def create_job(session: Session, fund_code: str, as_of: date | None) -> tuple[ResearchJob, bool]:
    """A queued job for the fund, or the active one: (job, created).

    The caller checks that the active job is the one it asked for (same fund and date).
    """
    if (active := active_job(session)) is not None:
        return active, False
    job = ResearchJob(fund_code=fund_code, as_of=as_of, state=JobState.QUEUED, progress=[])
    session.add(job)
    session.commit()
    session.refresh(job)
    return job, True


def get_job(session: Session, job_id: int) -> ResearchJob | None:
    return session.get(ResearchJob, job_id)


def list_jobs(session: Session, fund_code: str | None = None, limit: int = 20) -> list[ResearchJob]:
    """Newest first."""
    query = select(ResearchJob).order_by(ResearchJob.id.desc()).limit(limit)
    if fund_code:
        query = query.where(ResearchJob.fund_code == fund_code)
    return list(session.scalars(query))


def _change(session: Session, job_id: int, **values: Any) -> None:
    session.execute(update(ResearchJob).where(ResearchJob.id == job_id).values(**values))
    session.commit()


def mark_running(session: Session, job_id: int) -> None:
    _change(session, job_id, state=JobState.RUNNING, started_at=_now())


def add_progress(session: Session, job_id: int, fund_code: str, stage: str) -> None:
    """One more stage of one fund: listing, downloading or extracting (research_fund's progress)."""
    job = session.get(ResearchJob, job_id)
    if job is None:
        return
    entry = {"fund_code": fund_code, "stage": stage, "at": _now().isoformat()}
    job.progress = [*job.progress, entry]  # a new list, so the JSON column is written
    session.commit()


def save_partial(session: Session, job_id: int, result: dict[str, Any]) -> None:
    """The steps done so far, while the job is still running (#89): the screen fills them in."""
    _change(session, job_id, result=result)


def finish(session: Session, job_id: int, result: dict[str, Any]) -> None:
    _change(session, job_id, state=JobState.DONE, result=result, finished_at=_now())


def fail(session: Session, job_id: int, error: str, result: dict[str, Any] | None = None) -> None:
    _change(session, job_id, state=JobState.FAILED, error=error, result=result, finished_at=_now())


def fail_interrupted(session: Session) -> int:
    """At API start: jobs left queued or running belong to a process that is gone. Returns how many.

    research_fund resumes where it stopped, so starting the same research again is cheap.
    """
    result = session.execute(
        update(ResearchJob)
        .where(ResearchJob.state.in_(ACTIVE))
        .values(state=JobState.FAILED, error=INTERRUPTED, finished_at=_now())
    )
    session.commit()
    return result.rowcount or 0
