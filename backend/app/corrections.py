"""Corrections and resolutions of an extraction run (#33, REQ-11).

Three actions, all kept as separate rows next to the untouched extraction (storage.corrections):
- correct a field of a row;
- resolve a row's issues with a note, changing nothing (e.g. KAP's own misprint, BGP 263);
- resolve the report's report-level issues with a note (e.g. ZBJ, EIB).
Every action needs a note and a reviewer name. Once everything that flagged a run is reviewed,
the run counts as ok for look-through (decision 0008).
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from extraction import isin as isin_mod
from storage import corrections, documents, extractions
from storage.db import get_session
from storage.models import Correction, CorrectionField, ExtractionRun

router = APIRouter(prefix="/documents", tags=["corrections"])

SessionDep = Annotated[Session, Depends(get_session)]
RowNo = Annotated[int, Path(ge=1)]


class ReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    note: str = Field(min_length=3, description="Why: what the reviewer checked in the PDF")
    created_by: str = Field(min_length=2, max_length=64, description="Reviewer's name")


class CorrectionInput(ReviewInput):
    field: CorrectionField
    value: str = Field(
        min_length=1,
        description="New value as the API writes it: decimals as '0.0572', weight as a fraction"
        " in the row's stored weight_basis, asset_type as its value",
    )


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    row_no: int | None = Field(description="None: a resolution of the report as a whole")
    field: CorrectionField | None = Field(description="None: a resolution, nothing was changed")
    old_value: str | None
    new_value: str | None
    note: str
    created_by: str
    created_at: datetime


NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "No such document, run or row"}}
NOTHING_TO_RESOLVE = {status.HTTP_409_CONFLICT: {"description": "Nothing to resolve there"}}


def _require_run(session: Session, document_id: int, run_id: UUID) -> ExtractionRun:
    if documents.get_document(session, document_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"document {document_id} not found")
    run = extractions.get_run(session, run_id)
    if run is None or run.document_id != document_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"run {run_id} not found for document {document_id}"
        )
    return run


def _out(correction: Correction) -> CorrectionOut:
    return CorrectionOut.model_validate(correction)


@router.get("/{document_id}/runs/{run_id}/corrections", responses=NOT_FOUND)
def list_corrections(document_id: int, run_id: UUID, session: SessionDep) -> list[CorrectionOut]:
    """Every correction and resolution of a run, oldest first."""
    _require_run(session, document_id, run_id)
    return [_out(c) for c in corrections.list_corrections(session, run_id)]


@router.post(
    "/{document_id}/runs/{run_id}/holdings/{row_no}/corrections",
    status_code=status.HTTP_201_CREATED,
    responses=NOT_FOUND,
)
def add_correction(
    document_id: int, run_id: UUID, row_no: RowNo, body: CorrectionInput, session: SessionDep
) -> CorrectionOut:
    """Correct one field of one row. The extracted row is kept; the correction is a new record."""
    run = _require_run(session, document_id, run_id)
    if body.field is CorrectionField.ISIN and not isin_mod.is_valid(body.value):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"isin: {body.value!r} is not a valid ISIN"
        )
    try:
        correction = corrections.add_correction(
            session, run, row_no, body.field, body.value, note=body.note, created_by=body.created_by
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
    except corrections.CorrectionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return _out(correction)


@router.post(
    "/{document_id}/runs/{run_id}/holdings/{row_no}/resolutions",
    status_code=status.HTTP_201_CREATED,
    responses=NOT_FOUND | NOTHING_TO_RESOLVE,
)
def resolve_row(
    document_id: int, run_id: UUID, row_no: RowNo, body: ReviewInput, session: SessionDep
) -> CorrectionOut:
    """Resolve a row's issues with a note, changing nothing: the stored row is right as is."""
    run = _require_run(session, document_id, run_id)
    try:
        resolution = corrections.add_resolution(
            session, run, row_no, note=body.note, created_by=body.created_by
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
    except corrections.NothingToResolve as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return _out(resolution)


@router.post(
    "/{document_id}/runs/{run_id}/resolutions",
    status_code=status.HTTP_201_CREATED,
    responses=NOT_FOUND | NOTHING_TO_RESOLVE,
)
def resolve_report(
    document_id: int, run_id: UUID, body: ReviewInput, session: SessionDep
) -> CorrectionOut:
    """Resolve the report-level issues of a run (row_no None) with a note, changing nothing."""
    run = _require_run(session, document_id, run_id)
    try:
        resolution = corrections.add_resolution(
            session, run, None, note=body.note, created_by=body.created_by
        )
    except corrections.NothingToResolve as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return _out(resolution)
