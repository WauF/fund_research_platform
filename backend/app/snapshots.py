"""Save an exposure result and open it later (#68, #93).

POST /funds/{code}/snapshots computes the exposure as GET /funds/{code}/exposure does and keeps it
with everything it used: the runs and their documents, every reviewer decision on those runs, the
KAP sources, the date and settings asked for, and the code version. GET lists and reads them. The
screen compares two: the demo case is "correct a value, recompute, show before and after".
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.funds import ExposureResponse, get_fund_exposure
from storage import corrections, documents, extractions, snapshots
from storage.db import get_session
from storage.objects import ObjectStore, get_object_store

router = APIRouter(prefix="/funds", tags=["snapshots"])
SessionDep = Annotated[Session, Depends(get_session)]
StoreDep = Annotated[ObjectStore, Depends(get_object_store)]
FundCode = Annotated[str, Path(pattern=r"^[A-Z0-9]{2,6}$")]


class SnapshotInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    note: str = Field(
        min_length=3, description="Why this result is kept, e.g. 'before fixing TPC 6'"
    )
    created_by: str = Field(min_length=2, max_length=64)
    as_of: date | None = None
    cutoff: float = Field(default=0.0005, ge=0, le=1)


class SnapshotDecision(BaseModel):
    """A reviewer decision on a run, as it was when the snapshot was taken."""

    id: int
    row_no: int | None
    field: str | None
    old_value: str | None
    new_value: str | None
    note: str
    created_by: str
    created_at: datetime


class SnapshotRun(BaseModel):
    """One report the result used: which run of which PDF, and what was decided on it."""

    fund_code: str
    period_end: str | None
    extraction_run_id: str | None
    document_id: int | None
    pdf_sha256: str | None
    original_filename: str | None
    model: str | None
    prompt_version: str | None
    kap_url: str | None = None
    published_at: datetime | None = None
    revision: str | None = None
    text_source: str | None = None
    decisions: list[SnapshotDecision] = []


class SnapshotSummary(BaseModel):
    id: str
    fund_code: str
    created_at: datetime
    note: str
    created_by: str
    code_version: str
    as_of: date | None
    reference_date: str | None
    total: float
    coverage: float


class Snapshot(SnapshotSummary):
    cutoff: float
    runs: list[SnapshotRun]
    result: ExposureResponse


def _runs(session: Session, result: ExposureResponse) -> list[SnapshotRun]:
    runs = []
    for item in result.inputs:
        run = (
            extractions.get_run(session, UUID(item.extraction_run_id))
            if item.extraction_run_id
            else None
        )
        document = documents.get_document(session, item.document_id) if item.document_id else None
        decisions = (
            [
                SnapshotDecision(
                    id=c.id,
                    row_no=c.row_no,
                    field=c.field.value if c.field else None,
                    old_value=c.old_value,
                    new_value=c.new_value,
                    note=c.note,
                    created_by=c.created_by,
                    created_at=c.created_at,
                )
                for c in corrections.list_corrections(session, run.id)
            ]
            if run
            else []
        )
        runs.append(
            SnapshotRun(
                **item.model_dump(
                    include=set(SnapshotRun.model_fields) & set(type(item).model_fields)
                ),
                pdf_sha256=document.sha256 if document else None,
                original_filename=document.original_filename if document else None,
                model=run.model if run else None,
                prompt_version=run.prompt_version if run else None,
                decisions=decisions,
            )
        )
    return runs


def _summary(document: dict) -> SnapshotSummary:
    return SnapshotSummary.model_validate(document)


@router.post(
    "/{fund_code}/snapshots",
    response_model=Snapshot,
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_404_NOT_FOUND: {"description": "No result to save for the fund"}},
)
def save_snapshot(
    fund_code: FundCode, body: SnapshotInput, session: SessionDep, store: StoreDep
) -> Snapshot:
    """Compute the fund's exposure now and keep it, with what it used. It is never changed."""
    result = get_fund_exposure(
        fund_code,
        session,
        include_graph=False,
        cutoff=body.cutoff,
        top_k_paths=5,
        compare_with=None,
        as_of=body.as_of,
    )
    document = {
        "fund_code": fund_code,
        "created_at": datetime.now(UTC),
        "note": body.note,
        "created_by": body.created_by,
        "code_version": get_settings().build_version,
        "as_of": body.as_of,
        "cutoff": body.cutoff,
        "reference_date": result.reference_date,
        "total": result.total,
        "coverage": result.coverage,
        "runs": [run.model_dump(mode="json") for run in _runs(session, result)],
        "result": result.model_dump(mode="json"),
    }
    snapshot_id = snapshots.save(store, fund_code, document)
    return Snapshot.model_validate({**document, "id": snapshot_id})


@router.get("/{fund_code}/snapshots", response_model=list[SnapshotSummary])
def list_snapshots(fund_code: FundCode, store: StoreDep) -> list[SnapshotSummary]:
    """The fund's saved results, newest first."""
    found = (snapshots.load(store, fund_code, i) for i in snapshots.list_ids(store, fund_code))
    return [_summary(document) for document in found if document is not None]


@router.get(
    "/{fund_code}/snapshots/{snapshot_id}",
    response_model=Snapshot,
    responses={status.HTTP_404_NOT_FOUND: {"description": "No such snapshot"}},
)
def get_snapshot(fund_code: FundCode, snapshot_id: str, store: StoreDep) -> Snapshot:
    document = snapshots.load(store, fund_code, snapshot_id)
    if document is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"snapshot {snapshot_id} of {fund_code} not found"
        )
    return Snapshot.model_validate(document)
