"""Reviewer corrections and resolutions, and the effective state of a run (#33, #71).

The extracted records and the run's issues are never changed. A reviewer's decision is a separate
row in `corrections`; the effective state is computed from both, decision by decision in order:

- A field correction changes the row's value, and the checks that read that field run again on the
  corrected row (RECHECKED, extraction.validation.check_corrected_row): an issue they no longer
  find is gone, one they still or newly find is open again. So a correction can't hide a second
  problem, and a wrong value typed into an ok report flags it. Other issues of the row stay open.
- A resolution ("resolve with a note") clears the issue codes it names, of its row or (row_no
  None) of the report. Without codes (issue_codes None, every decision before #71) it clears all
  of them that are open at that point, not issues a later correction raises.
- A record that needed review counts as ok once nothing that flagged it is open: its own row
  issues and, if the report has report-level issues, those too. A record flagged for no recorded
  reason needs a resolution of its own row (or of the report, for the summary).
- A run counts as ok once no issue is open and every record counts as ok. Look-through then uses
  it (latest_run(only_ok=True), decision 0008).
- Weights that are not on a known basis (weight_basis unknown, issue weight_basis_unknown) can't be
  reviewed away: look-through would mix them with FTD weights, and weight_basis is not a field a
  reviewer can correct. Such a run stays needs_review whatever is resolved; it needs a new run.
- Each decision says what the reviewer found (CorrectionOutcome): the extraction misread the
  value, the PDF itself is wrong, the row is missing and can't be fixed, or the record is right.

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

from extraction.validation import check_corrected_row, check_corrected_totals
from schemas.holding import AssetType, Holding, ReportSummary, Status, WeightBasis
from storage.db import Base
from storage.models import (
    Correction,
    CorrectionField,
    CorrectionOutcome,
    ExtractionRun,
    HoldingRow,
)

# Issues a reviewer's note can't clear: the extraction itself has to be redone.
UNRESOLVABLE = frozenset({"weight_basis_unknown"})

# Issue code -> the corrected fields that run its check again (check_corrected_row).
F = CorrectionField
RECHECKED: dict[str, frozenset[CorrectionField]] = {
    "weight_value_mismatch": frozenset({F.VALUE, F.WEIGHT}),
    "isin_check_digit": frozenset({F.ISIN}),
    "fund_code_missing": frozenset({F.HELD_FUND_CODE, F.ASSET_TYPE, F.ISIN}),
}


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


def _issue(code: str, message: str, row_no: int | None, **extra: Any) -> dict[str, Any]:
    return {"code": code, "message": message, "row_no": row_no, **extra}


def effective_run(
    run: ExtractionRun, corrections: Sequence[Correction] | None = None
) -> EffectiveRun:
    """The run's records with reviewers' decisions applied, in the order they were made.

    Nothing is written. open_issues are the issues still open: the run's own, and those a check run
    again on a corrected row found (with after_correction True).
    """
    decisions = sorted(run.corrections if corrections is None else corrections, key=lambda c: c.id)
    summary = _to_schema(run.summary, ReportSummary) if run.summary is not None else None
    raw = {row.row_no: _to_schema(row, Holding) for row in run.holdings}
    current = dict(raw)

    row_open: dict[int, dict[str, dict[str, Any]]] = {}
    report_open: dict[str, dict[str, Any]] = {}
    for issue in run.issues:
        target = (
            report_open if issue.get("row_no") is None else row_open.setdefault(issue["row_no"], {})
        )
        target.setdefault(issue["code"], dict(issue))
    flagged_rows = set(row_open)
    report_flagged = bool(report_open)
    report_codes = set(report_open)
    resolved_rows: set[int | None] = set()

    for c in decisions:
        if c.field is not None and c.row_no is not None and c.row_no in current:
            h = current[c.row_no]
            h = Holding.model_validate(
                {**h.model_dump(), str(c.field): parse_value(c.field, c.new_value or "")}
            )
            current[c.row_no] = h
            rechecked = {code for code, fields in RECHECKED.items() if c.field in fields}
            open_now = row_open.setdefault(c.row_no, {})
            for code in rechecked:
                open_now.pop(code, None)
            for found in check_corrected_row(h, summary):
                if found.code in rechecked:
                    open_now[found.code] = _issue(
                        found.code, found.message, c.row_no, after_correction=True
                    )
            if summary is not None and c.field in (F.VALUE, F.WEIGHT):
                # A totals issue the report had is checked again on the corrected values (#71):
                # fixing the misread row clears it, a wrong fix keeps it. A new totals issue is
                # not raised here; the row's own weight check already flags a wrong value.
                totals, checked = check_corrected_totals(list(current.values()), summary)
                for code in checked & report_codes:
                    report_open.pop(code, None)
                for found in totals:
                    if found.code in report_codes:
                        report_open[found.code] = _issue(
                            found.code, found.message, None, after_correction=True
                        )
        elif c.field is None:
            target = report_open if c.row_no is None else row_open.setdefault(c.row_no, {})
            resolved_rows.add(c.row_no)
            for code in list(target):
                if code not in UNRESOLVABLE and (c.issue_codes is None or code in c.issue_codes):
                    del target[code]

    holdings = []
    for row_no, h in current.items():
        if row_open.get(row_no):
            status = Status.NEEDS_REVIEW
        elif raw[row_no].status is Status.NEEDS_REVIEW:
            unexplained = row_no not in flagged_rows and not report_flagged
            still_flagged = (report_flagged and bool(report_open)) or (
                unexplained and row_no not in resolved_rows
            )
            status = Status.NEEDS_REVIEW if still_flagged else Status.OK
        else:
            status = Status.OK
        holdings.append(h if h.status is status else h.model_copy(update={"status": status}))

    if summary is not None and summary.status is Status.NEEDS_REVIEW:
        cleared = not report_open if report_flagged else None in resolved_rows
        if cleared:
            summary = summary.model_copy(update={"status": Status.OK})

    open_issues = [*report_open.values(), *(i for row in row_open.values() for i in row.values())]
    records_ok = (
        all(h.status is Status.OK for h in holdings)
        and all(h.weight_basis is not WeightBasis.UNKNOWN for h in holdings)
        and (summary is None or summary.status is Status.OK)
    )
    status = Status.OK if not open_issues and records_ok else Status.NEEDS_REVIEW
    return EffectiveRun(status, holdings, summary, open_issues)


def effective_status(run: ExtractionRun) -> Status:
    if run.status is Status.OK and not run.corrections:
        return Status.OK  # nothing was flagged, and nothing changed since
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
    outcome: CorrectionOutcome | None = CorrectionOutcome.VALUE_FIXED,
    created_at: datetime | None = None,
) -> Correction:
    """Correct one field of one row. LookupError: no such row; CorrectionError: invalid value.

    The new value must still make a valid Holding (e.g. held_fund_code only on fund rows, a weight
    between -1 and 1). old_value is the field's effective value just before this correction.
    outcome: value_fixed (the extraction misread it) or pdf_wrong (the PDF itself is wrong).
    created_at: when the decision was made, if not now (scripts.import_reviews keeps the original).
    """
    outcome = None if outcome is None else CorrectionOutcome(outcome)  # None: imported, pre-#71
    if outcome not in (None, CorrectionOutcome.VALUE_FIXED, CorrectionOutcome.PDF_WRONG):
        raise CorrectionError(f"a field correction is value_fixed or pdf_wrong, not {outcome}")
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
            outcome=outcome,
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
    issue_codes: Sequence[str] | None = None,
    outcome: CorrectionOutcome | None = CorrectionOutcome.CHECKED,
    created_at: datetime | None = None,
) -> Correction:
    """Mark a row's issues (or, with row_no None, the report's) as reviewed, changing nothing.

    issue_codes: the open issues this note is about; None: all of them (as before #71).
    outcome: checked (the record is right), pdf_wrong (the PDF is wrong, the record shows what it
    prints) or row_missing (a row the report lacks or we can't read, and can't fix).
    LookupError: no such row. NothingToResolve: the row or report has no issue to resolve.
    CorrectionError: a code that isn't open there, or an outcome a resolution can't have.
    """
    outcome = None if outcome is None else CorrectionOutcome(outcome)  # None: imported, pre-#71
    if outcome is CorrectionOutcome.VALUE_FIXED:
        raise CorrectionError("value_fixed needs a field correction, not a resolution")
    open_codes = {
        i["code"] for i in effective_run(run).open_issues if i.get("row_no") == row_no
    } - UNRESOLVABLE
    if row_no is None:
        report_issues = [i for i in run.issues if i.get("row_no") is None]
        if not report_issues:
            raise NothingToResolve("the report has no report-level issue to resolve")
        if all(i.get("code") in UNRESOLVABLE for i in report_issues):
            codes = ", ".join(sorted({i["code"] for i in report_issues}))
            raise NothingToResolve(f"{codes} can't be resolved with a note: the run must be redone")
    else:
        row = _row(run, row_no)
        has_issue = open_codes or any(i.get("row_no") == row_no for i in run.issues)
        if not has_issue and row.status is not Status.NEEDS_REVIEW:
            raise NothingToResolve(f"row {row_no} has no issue to resolve")
    if issue_codes is not None:
        codes = sorted(set(issue_codes))
        where = "the report" if row_no is None else f"row {row_no}"
        if not codes:
            raise CorrectionError("issue_codes is empty: name the issues the note is about")
        if unknown := [code for code in codes if code not in open_codes]:
            still = ", ".join(sorted(open_codes)) or "none"
            raise CorrectionError(f"{', '.join(unknown)} is not open on {where} (open: {still})")
        issue_codes = codes
    return _save(
        session,
        Correction(
            extraction_run_id=run.id,
            row_no=row_no,
            note=note,
            issue_codes=None if issue_codes is None else list(issue_codes),
            outcome=outcome,
            created_by=created_by,
            **({"created_at": created_at} if created_at else {}),
        ),
    )
