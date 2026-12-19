"""Reviewer corrections and resolutions, and the effective state of a run (#33).

The extracted records and the run's issues are never changed. A reviewer's decision is a separate
row in `corrections`; the effective state is computed from both:

- A row is reviewed once it has any correction or resolution. The report as a whole (issues with
  row_no None) is reviewed once it has a resolution with row_no None.
- A record that needed review counts as ok once everything that flagged it is reviewed: its own
  row issues and, if the report has report-level issues, the report too.
- A run counts as ok once every issue is reviewed and every record counts as ok. Look-through then
  uses it (latest_run(only_ok=True), decision 0008).
- Field corrections are applied to the effective records: the latest one per (row, field) wins.
- Weights that are not on a known basis (weight_basis unknown, issue weight_basis_unknown) can't be
  reviewed away: look-through would mix them with FTD weights, and weight_basis is not a field a
  reviewer can correct. Such a run stays needs_review whatever is resolved; it needs a new run.

Evaluation (extraction/evaluate.py) must keep scoring the raw extraction, never these records:
otherwise corrections would inflate the accuracy number (criterion 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from schemas.holding import AssetType, Holding, ReportSummary, Status, WeightBasis
from storage.db import Base
from storage.models import Correction, CorrectionField, ExtractionRun, HoldingRow

# Issues a reviewer's note can't clear: the extraction itself has to be redone.
UNRESOLVABLE = frozenset({"weight_basis_unknown"})


class CorrectionError(ValueError):
    """The correction or resolution is not valid for this run (the API answers 4xx)."""


class NothingToResolve(CorrectionError):
    """A resolution was asked for a row or report that has no issue."""


def _to_schema[T: Holding | ReportSummary](row: Base, model: type[T]) -> T:
    fields = {
        column.key: getattr(row, column.key)
        for column in row.__table__.columns
        if column.key in model.model_fields
    }
    return model.model_validate(fields)


def as_text(value: Any) -> str | None:
    """A field value in the form the API uses: '0.0572', '40073740.62', 'fund'."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def parse_value(field_: CorrectionField, text: str) -> Any:
    """The API's string for a field as the Python value of that Holding field."""
    text = text.strip()
    if field_ in (CorrectionField.VALUE, CorrectionField.WEIGHT):
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise CorrectionError(f"{field_}: {text!r} is not a number") from None
        if not number.is_finite():
            raise CorrectionError(f"{field_}: {text!r} is not a number")
        return number
    if field_ is CorrectionField.ASSET_TYPE:
        try:
            return AssetType(text)
        except ValueError:
            raise CorrectionError(f"asset_type: {text!r} is not an asset type") from None
    return text.upper()


def list_corrections(session: Session, run_id: Any) -> list[Correction]:
    query = select(Correction).where(Correction.extraction_run_id == run_id).order_by(Correction.id)
    return list(session.scalars(query))


@dataclass
class EffectiveRun:
    """A run as look-through and the review screen should see it after review."""

    status: Status
    holdings: list[Holding]
    summary: ReportSummary | None
    open_issues: list[dict[str, Any]] = field(default_factory=list)


def effective_run(
    run: ExtractionRun, corrections: Sequence[Correction] | None = None
) -> EffectiveRun:
    """The run's records with reviewers' decisions applied. Nothing is written."""
    corrections = list(run.corrections) if corrections is None else list(corrections)
    reviewed = {c.row_no for c in corrections}
    row_issue_rows = {i["row_no"] for i in run.issues if i.get("row_no") is not None}
    report_level = any(i.get("row_no") is None for i in run.issues)
    report_cleared = None in reviewed

    latest: dict[tuple[int, CorrectionField], Correction] = {}
    for c in sorted(corrections, key=lambda c: c.id):
        if c.field is not None and c.row_no is not None:
            latest[(c.row_no, c.field)] = c

    holdings = []
    for row in run.holdings:
        h = _to_schema(row, Holding)
        updates: dict[str, Any] = {
            str(f): parse_value(f, c.new_value or "")
            for (row_no, f), c in latest.items()
            if row_no == h.row_no
        }
        if h.status is Status.NEEDS_REVIEW:
            row_cleared = h.row_no in reviewed
            # Clear only what is known to have flagged it; an unexplained flag needs the row.
            cleared = (
                (row_cleared or h.row_no not in row_issue_rows)
                and (report_cleared or not report_level)
                and (row_cleared or h.row_no in row_issue_rows or report_level)
            )
            if cleared:
                updates["status"] = Status.OK
        if updates:
            h = Holding.model_validate({**h.model_dump(), **updates})
        holdings.append(h)

    summary = _to_schema(run.summary, ReportSummary) if run.summary is not None else None
    if summary is not None and summary.status is Status.NEEDS_REVIEW and report_cleared:
        summary = summary.model_copy(update={"status": Status.OK})

    open_issues = [
        i for i in run.issues if i.get("row_no") not in reviewed or i.get("code") in UNRESOLVABLE
    ]
    records_ok = (
        all(h.status is Status.OK for h in holdings)
        and all(h.weight_basis is not WeightBasis.UNKNOWN for h in holdings)
        and (summary is None or summary.status is Status.OK)
    )
    status = Status.OK if not open_issues and records_ok else Status.NEEDS_REVIEW
    return EffectiveRun(status, holdings, summary, open_issues)


def effective_status(run: ExtractionRun) -> Status:
    if run.status is Status.OK:
        return Status.OK  # nothing was flagged; corrections may change values, not the status
    return effective_run(run).status


def _row(run: ExtractionRun, row_no: int) -> HoldingRow:
    for row in run.holdings:
        if row.row_no == row_no:
            return row
    raise LookupError(f"row {row_no} not found in run {run.id}")


def _save(session: Session, correction: Correction) -> Correction:
    session.add(correction)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(correction)
    return correction


def add_correction(
    session: Session,
    run: ExtractionRun,
    row_no: int,
    field_: CorrectionField,
    new_value: str,
    *,
    note: str,
    created_by: str,
    created_at: datetime | None = None,
) -> Correction:
    """Correct one field of one row. LookupError: no such row; CorrectionError: invalid value.

    The new value must still make a valid Holding (e.g. held_fund_code only on fund rows, a weight
    between -1 and 1). old_value is the field's effective value just before this correction.
    created_at: when the decision was made, if not now (scripts.import_reviews keeps the original).
    """
    _row(run, row_no)
    current = next(h for h in effective_run(run).holdings if h.row_no == row_no)
    value = parse_value(field_, new_value)
    try:
        Holding.model_validate({**current.model_dump(), str(field_): value})
    except ValidationError as exc:
        reason = "; ".join(e["msg"] for e in exc.errors())
        raise CorrectionError(f"{field_}: {reason}") from None
    return _save(
        session,
        Correction(
            extraction_run_id=run.id,
            row_no=row_no,
            field=field_,
            old_value=as_text(getattr(current, str(field_))),
            new_value=as_text(value),
            note=note,
            created_by=created_by,
            **({"created_at": created_at} if created_at else {}),
        ),
    )


def add_resolution(
    session: Session,
    run: ExtractionRun,
    row_no: int | None,
    *,
    note: str,
    created_by: str,
    created_at: datetime | None = None,
) -> Correction:
    """Mark a row's issues (or, with row_no None, the report's) as reviewed, changing nothing.

    LookupError: no such row. NothingToResolve: the row or report has no issue to resolve.
    """
    if row_no is None:
        report_issues = [i for i in run.issues if i.get("row_no") is None]
        if not report_issues:
            raise NothingToResolve("the report has no report-level issue to resolve")
        if all(i.get("code") in UNRESOLVABLE for i in report_issues):
            codes = ", ".join(sorted({i["code"] for i in report_issues}))
            raise NothingToResolve(f"{codes} can't be resolved with a note: the run must be redone")
    else:
        row = _row(run, row_no)
        has_issue = any(i.get("row_no") == row_no for i in run.issues)
        if not has_issue and row.status is not Status.NEEDS_REVIEW:
            raise NothingToResolve(f"row {row_no} has no issue to resolve")
    return _save(
        session,
        Correction(
            extraction_run_id=run.id,
            row_no=row_no,
            note=note,
            created_by=created_by,
            **({"created_at": created_at} if created_at else {}),
        ),
    )
