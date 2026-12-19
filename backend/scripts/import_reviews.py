"""Load the reviewers' decisions from data/review_decisions.json into this database (#67, #91).

    set -a; . ../.env; set +a
    uv run python -m scripts.ingest_corpus && uv run python -m scripts.ingest_corpus --llm
    uv run python -m scripts.import_reviews

scripts.export_reviews writes the file, keyed by what every database shares: the PDF's sha256,
the run's model and prompt version, and the row number. Each decision also says what it was made
on, and is refused here if this database's extraction differs:
- `rows_sha256`: every row of the run, as look-through uses them;
- `row`: the row's quote, name, value and ISIN as extracted;
- `issues`: the issue codes on that row (or on the report, row_no null);
- `old_value`: a field's effective value just before the correction.

Decisions go in in file order, because the latest correction of a field wins. A decision that is
already there (same run, row, field, value, note and reviewer) is not added again, so running this
twice changes nothing the second time. The original reviewer and time are kept.

Each decision prints one line. A decision for a PDF this database doesn't have is skipped (only part
of the corpus was loaded); one that finds the PDF but can't be applied as it was made is refused,
and the exit code is 1: the numbers would not be the ones the decisions were made for.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from scripts.export_reviews import ROOT, rows_sha256
from storage import corrections
from storage.models import CorrectionField, Document, ExtractionRun

DEFAULT_FILE = ROOT / "data" / "review_decisions.json"


class Outcome(StrEnum):
    APPLIED = "applied"
    ALREADY = "already there"
    SKIPPED = "skipped"
    REFUSED = "refused"


@dataclass(frozen=True)
class Result:
    decision: dict[str, Any]
    outcome: Outcome
    detail: str = ""

    def line(self) -> str:
        d = self.decision
        where = f"row {d['row_no']}" if d["row_no"] is not None else "report"
        what = f"{d['field']} -> {d['new_value']}" if d["field"] else "resolution"
        text = f"{d['fund_code'] or '?':<5} {where:<8} {what:<34} {self.outcome}"
        return f"{text}: {self.detail}" if self.detail else text


def _runs(session: Session, decision: dict[str, Any]) -> list[ExtractionRun] | None:
    """Runs of the decision's PDF by its model and prompt; None if the PDF isn't here at all."""
    document = session.scalar(select(Document).where(Document.sha256 == decision["pdf_sha256"]))
    if document is None:
        return None
    query = select(ExtractionRun).where(
        ExtractionRun.document_id == document.id, ExtractionRun.model == decision["model"]
    )
    prompt = decision["prompt_version"]
    query = query.where(
        ExtractionRun.prompt_version.is_(None)
        if prompt is None
        else ExtractionRun.prompt_version == prompt
    )
    return list(session.scalars(query.order_by(ExtractionRun.created_at.desc())))


def _row_as_extracted(run: ExtractionRun, row_no: int) -> dict[str, Any] | None:
    row = next((h for h in run.holdings if h.row_no == row_no), None)
    if row is None:
        return None
    return {
        "quote": row.quote,
        "name": row.name,
        "value": corrections.as_text(row.value),
        "isin": row.isin,
    }


def _issues(run: ExtractionRun, row_no: int | None) -> list[str]:
    return sorted(i["code"] for i in run.issues if i.get("row_no") == row_no)


def _already_there(run: ExtractionRun, decision: dict[str, Any]) -> bool:
    return any(
        c.row_no == decision["row_no"]
        and (c.field.value if c.field else None) == decision["field"]
        and c.new_value == decision["new_value"]
        and c.note == decision["note"]
        and c.created_by == decision["created_by"]
        and c.issue_codes == decision.get("issue_codes")
        for c in run.corrections
    )


def _why_not(run: ExtractionRun, decision: dict[str, Any]) -> str | None:
    """Why this run is not what the decision was made on; None if it is."""
    if rows_sha256(run) != decision["rows_sha256"]:
        return "the run's rows differ from the ones reviewed (rows_sha256)"
    row_no = decision["row_no"]
    if row_no is not None and _row_as_extracted(run, row_no) != decision["row"]:
        return f"row {row_no} differs from the one reviewed"
    if _issues(run, row_no) != decision["issues"]:
        found = ", ".join(_issues(run, row_no)) or "none"
        return f"issues differ: reviewed {', '.join(decision['issues']) or 'none'}, now {found}"
    return None


def _apply(session: Session, run: ExtractionRun, decision: dict[str, Any]) -> Result:
    created_at = datetime.fromisoformat(decision["created_at"])
    # issue_codes and outcome came with #71; a decision from before has neither (None).
    who = {
        "note": decision["note"],
        "created_by": decision["created_by"],
        "outcome": decision.get("outcome"),
    }
    if decision["field"] is None:
        try:
            corrections.add_resolution(
                session,
                run,
                decision["row_no"],
                issue_codes=decision.get("issue_codes"),
                created_at=created_at,
                **who,
            )
        except corrections.CorrectionError as exc:
            return Result(decision, Outcome.REFUSED, str(exc))
        return Result(decision, Outcome.APPLIED)

    field_ = CorrectionField(decision["field"])
    effective = corrections.effective_run(run).holdings
    current = next(h for h in effective if h.row_no == decision["row_no"])
    before = corrections.as_text(getattr(current, field_.value))
    if before != decision["old_value"]:
        return Result(
            decision,
            Outcome.REFUSED,
            f"{field_} is {before!r} before it, not {decision['old_value']!r} as when reviewed",
        )
    try:
        corrections.add_correction(
            session,
            run,
            decision["row_no"],
            field_,
            decision["new_value"],
            created_at=created_at,
            **who,
        )
    except corrections.CorrectionError as exc:
        return Result(decision, Outcome.REFUSED, str(exc))
    return Result(decision, Outcome.APPLIED)


def import_decisions(session: Session, decisions: list[dict[str, Any]]) -> list[Result]:
    """Apply the decisions in order; one Result each. Commits each applied decision."""
    results = []
    for decision in decisions:
        runs = _runs(session, decision)
        if runs is None:
            results.append(Result(decision, Outcome.SKIPPED, "this PDF isn't loaded here"))
            continue
        if not runs:
            prompt = decision["prompt_version"] or "no prompt version"
            detail = f"no run by {decision['model']} ({prompt}) of this PDF"
            results.append(Result(decision, Outcome.REFUSED, detail))
            continue
        reasons = {run.id: _why_not(run, decision) for run in runs}
        matching = [run for run in runs if reasons[run.id] is None]
        if not matching:  # the newest run's reason is the one that matters
            results.append(Result(decision, Outcome.REFUSED, reasons[runs[0].id] or ""))
            continue
        run = matching[0]  # several identical runs: the newest, as exposure would pick
        if _already_there(run, decision):
            results.append(Result(decision, Outcome.ALREADY))
            continue
        results.append(_apply(session, run, decision))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", type=Path, default=DEFAULT_FILE)
    args = parser.parse_args(argv)
    decisions = json.loads(args.file.read_text(encoding="utf-8"))

    from storage.db import get_engine

    with sessionmaker(get_engine())() as session:
        results = import_decisions(session, decisions)
    for result in results:
        print(result.line())
    counts = {outcome: sum(r.outcome is outcome for r in results) for outcome in Outcome}
    print(", ".join(f"{count} {outcome}" for outcome, count in counts.items()))
    return 1 if counts[Outcome.REFUSED] else 0


if __name__ == "__main__":
    sys.exit(main())
