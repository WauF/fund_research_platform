"""Export the reviewers' decisions to data/review_decisions.json, so a clean install can have them.

    set -a; . ../.env; set +a
    uv run python -m scripts.export_reviews

Run ids and document ids differ in every database, so a decision is keyed by what is the same
everywhere: the PDF's sha256, the run's model and prompt version, and the row number. The same key
can still mean another extraction after the code changed, so a decision also says what it was made
on, and an import must refuse it if that differs:
- `row`: the row's quote, name, value and ISIN as extracted;
- `rows_sha256`: every row with all that look-through uses (see rows_sha256);
- `issues`: the open issues it answered. A run with others has something nobody has looked at.

Decisions on a held-out report are left out until its labels are finished: no TASLAK row, and a
second person's check of exactly this file in data/gold/kontrol.csv (a file can't tell by itself
that no row is missing). The person who labels it must not see our results. Run this again then.
Reads only; nothing in the database changes.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extraction.evaluate import read_gold
from storage.corrections import as_text
from storage.models import Correction, Document, ExtractionRun

ROOT = Path(__file__).resolve().parents[2]
HELD_OUT = ("GPB", "PGD", "PPI", "DSP")  # docs/notes/gold-set-rehberi.md


def fund_codes(root: Path) -> dict[str, str]:
    """PDF sha256 -> fund code, from the corpus list."""
    with open(root / "data" / "corpus.csv", encoding="utf-8") as f:
        return {r["sha256"]: r["fund_code"] for r in csv.DictReader(f)}


def labelled(code: str, root: Path) -> bool:
    """Is the report's gold file finished, and checked by a second person as it is now?"""
    path = root / "data" / "gold" / f"{code}_2026-09.csv"
    checks = root / "data" / "gold" / "kontrol.csv"  # written by scripts.gold_spot_check
    if not path.is_file() or not checks.is_file():
        return False
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with open(checks, encoding="utf-8") as f:
        checked = {(r["fund_code"], r["gold_sha256"]) for r in csv.DictReader(f)}
    gold = read_gold(path)
    return (code, digest) in checked and bool(gold) and not any(row.draft for row in gold)


def rows_sha256(run: ExtractionRun) -> str:
    """What the reviewer had in front of them, whatever the order or the number format."""
    rows = sorted(
        [
            h.row_no,
            h.quote,
            as_text(h.value),
            as_text(h.weight),
            str(h.weight_basis),
            str(h.asset_type),
            h.isin or "",
            h.held_fund_code or "",
            h.currency,
        ]
        for h in run.holdings
    )
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()


def export(session: Session, root: Path = ROOT) -> tuple[list[dict[str, Any]], list[str]]:
    """The decisions in the order they were made, and the fund codes of those held back."""
    funds = fund_codes(root)
    unlabelled = {c for c in HELD_OUT if not labelled(c, root)}
    decisions, held = [], []
    query = (
        select(Correction, ExtractionRun, Document)
        .join(ExtractionRun, Correction.extraction_run_id == ExtractionRun.id)
        .join(Document, ExtractionRun.document_id == Document.id)
        .order_by(Correction.id)
    )
    for correction, run, document in session.execute(query):
        fund = funds.get(document.sha256) or (run.holdings[0].fund_code if run.holdings else None)
        if fund in unlabelled:
            held.append(fund)
            continue
        row = next((h for h in run.holdings if h.row_no == correction.row_no), None)
        decisions.append(
            {
                "fund_code": fund,
                "pdf_sha256": document.sha256,
                "model": run.model,
                "prompt_version": run.prompt_version,
                "row_no": correction.row_no,
                "row": {
                    "quote": row.quote,
                    "name": row.name,
                    "value": as_text(row.value),
                    "isin": row.isin,
                }
                if row
                else None,
                "rows_sha256": rows_sha256(run),
                "issues": sorted(
                    i["code"] for i in run.issues if i.get("row_no") == correction.row_no
                ),
                "field": correction.field.value if correction.field else None,
                "old_value": correction.old_value,
                "new_value": correction.new_value,
                "note": correction.note,
                "issue_codes": correction.issue_codes,
                "outcome": correction.outcome.value if correction.outcome else None,
                "created_by": correction.created_by,
                "created_at": correction.created_at.isoformat(),
            }
        )
    return decisions, held


def main() -> int:
    from storage.db import get_engine

    with sessionmaker(get_engine())() as session:
        decisions, held = export(session)
    out = ROOT / "data" / "review_decisions.json"
    out.write_text(json.dumps(decisions, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(decisions)} decisions written to {out.relative_to(ROOT)}")
    if held:
        print(f"{len(held)} held back until the labels exist: {', '.join(sorted(set(held)))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
