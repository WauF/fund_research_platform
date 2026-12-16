"""Write an extraction to the database (decisions 0008 and 0009).

PDF text -> extraction (rule-based baseline or LLM) -> validation (FPD) -> total-value weights
(FTD) -> one extraction run with all its records, in a single transaction
(storage.extractions.save_extraction_run).
"""

from __future__ import annotations

from collections.abc import Sequence, Set
from dataclasses import replace
from uuid import uuid4

from sqlalchemy.orm import Session

from extraction.baseline import (
    BaselineResult,
    ReportMeta,
    UnsupportedTemplate,
    parse_report,
    to_total_basis,
)
from extraction.llm import LLMExtraction, validate_extraction
from extraction.ocr import is_ocr
from extraction.validation import (
    Issue,
    ValidationResult,
    check_total_weights,
    mark_flagged,
    validate_report,
)
from extraction.weights import to_total_basis as weights_to_total
from schemas.holding import Holding, WeightBasis
from storage.extractions import save_extraction_run
from storage.models import ExtractionRun


class ImpossibleWeight(ValueError):
    """A row is more than 100% of the fund: no template question, and the schema can't hold it."""


BASELINE_MODEL = "baseline"  # data contract, docs/veri-sozlesmesi.md §3.5


def ingest_baseline(
    session: Session,
    *,
    document_id: int,
    pages: Sequence[str],
    meta: ReportMeta | None = None,
    known_isins: set[str] | None = None,
    known_funds: Set[str] | None = None,
    text_source: str | None = None,
    extra_issues: Sequence[Issue] = (),
) -> ExtractionRun:
    """Extract one standard-template report and save it as a new extraction run.

    Raises UnsupportedTemplate for other report layouts (nothing is written). A faulty report is
    still saved: its records and the run are needs_review, with the reasons in run.issues.
    Baseline warnings (e.g. a row it could not read) become issues too, so the run is never ok when
    a row may be missing. extra_issues are the caller's own findings about the document.
    """
    run_id = uuid4()
    result = parse_report(list(pages), meta, run_id)
    if not result.holdings:
        # Saved, it would look like a finished extraction: an empty one can even pass the checks.
        raise UnsupportedTemplate("no rows found in the portfolio table")
    check = validate_report(
        result.holdings,
        result.summary,
        pages,
        known_isins,
        known_funds=known_funds,
        ocr=is_ocr(text_source),
    )
    # A printed total weight beyond 100% can't be stored: the computed one is, and a person looks.
    printed = result.printed_total_weights
    impossible = {row_no: w for row_no, w in printed.items() if w is not None and abs(w) > 1}
    validated = replace(
        result,
        holdings=check.holdings,
        summary=check.summary,
        printed_total_weights={n: w for n, w in printed.items() if n not in impossible},
    )
    misprints = [
        Issue("total_weight_mismatch", f"printed total weight is {w:.4f}; computed instead", row_no)
        for row_no, w in impossible.items()
    ]
    late = [*extra_issues, *misprints, *_final_issues(to_total_basis(validated), validated)]
    holdings, summary = mark_flagged(to_total_basis(validated), validated.summary, late)
    warnings = (Issue("baseline_warning", w) for w in result.warnings)
    issues = [*check.issues, *warnings, *late]
    return save_extraction_run(
        session,
        run_id=run_id,
        document_id=document_id,
        model=BASELINE_MODEL,
        holdings=holdings,
        summary=summary,
        issues=issues,
        text_source=text_source,
    )


def _final_issues(
    holdings: Sequence[Holding], before: ValidationResult | BaselineResult
) -> list[Issue]:
    """Checks on the weights as stored, the ones look-through uses.

    Validation saw the portfolio weights; the total ones can be a separately printed column. Rows
    left on another basis (unknown, or no summary to convert with) can't be resolved by a note:
    mixed with other funds they would break look-through, so the report needs a new extraction.
    """
    for h in holdings:
        if abs(h.weight) > 1:  # the schema can't hold it: saved, the run could never be read again
            raise ImpossibleWeight(f"row {h.row_no} is {h.weight:.2%} of the fund's total value")
    if any(h.weight_basis is not WeightBasis.TOTAL for h in holdings):
        return [Issue("weight_basis_unknown", "weights not converted to the total basis")]
    return check_total_weights(holdings, before.summary, before.holdings)


def ingest_llm(
    session: Session,
    *,
    document_id: int,
    extraction: LLMExtraction,
    pages: Sequence[str],
    known_isins: set[str] | None = None,
    known_funds: Set[str] | None = None,
    text_source: str | None = None,
    extra_issues: Sequence[Issue] = (),
) -> ExtractionRun:
    """Save an LLM extraction (live or recorded) as a new extraction run, on the total basis.

    Same order as the baseline: validate on the weights the model read, then convert to FTD.
    Model, prompt version and raw output are stored with the run (reproducibility). A faulty
    extraction is still saved, as needs_review. Rows whose basis the report does not state
    (unknown) cannot be converted; the run then gets an issue, so it never reaches look-through.
    """
    check = validate_extraction(
        extraction, list(pages), known_isins, known_funds=known_funds, ocr=is_ocr(text_source)
    )
    holdings = weights_to_total(check.holdings, check.summary)
    late = [*extra_issues, *_final_issues(holdings, check)]
    holdings, summary = mark_flagged(holdings, check.summary, late)
    issues = [*check.issues, *late]
    return save_extraction_run(
        session,
        run_id=extraction.run_id,
        document_id=document_id,
        model=extraction.model,
        holdings=holdings,
        summary=summary,
        issues=issues,
        prompt_version=extraction.prompt_version,
        raw_output=extraction.raw_output,
        text_source=text_source,
    )
