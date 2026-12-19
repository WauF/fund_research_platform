"""Load the primary reports of data/corpus.csv into the database with the rule-based baseline.

Run from backend/ with the stack up (POSTGRES_* and S3_* as in .env):
    uv run python -m scripts.ingest_corpus [--dry-run] [--force] [FUND ...]
    uv run python -m scripts.ingest_corpus --llm [--force] [FUND ...]

--llm loads the recorded LLM runs (tests/recorded/, see scripts/llm_manual.py) instead: each is
replayed through the same code as a live run and saved with its model and prompt version. A
recording made for another prompt version or another PDF is refused, never loaded silently. A
document that already has a run with the same model and prompt version is skipped unless --force,
so loading twice adds nothing.

For each report: the PDF is uploaded, then registered, in the same order as POST /documents (same
sha256 -> same document and object key, so a retry after a failed upload is safe), then extracted
and saved as a new extraction run. Reports outside the standard template are skipped. A document
that already has a baseline run is skipped unless --force.
--dry-run extracts and validates without touching the database or object storage.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from extraction.baseline import (
    ReportMeta,
    UnsupportedTemplate,
    check_template,
    detect_meta,
    parse_report,
)
from extraction.ingest import BASELINE_MODEL, ImpossibleWeight, ingest_baseline, ingest_llm
from extraction.llm import extract_with_llm, validate_extraction
from extraction.llm_client import RecordedClient, StaleRecording
from extraction.ocr import is_ocr
from extraction.pdf_text import extract_pages
from extraction.validation import validate_report
from schemas.holding import ReportKind
from storage.documents import add_document, storage_key_for
from storage.extractions import list_runs
from storage.objects import ObjectStore

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "backend" / "tests" / "recorded"


@dataclass
class Outcome:
    fund_code: str
    result: str  # saved | skipped | unsupported | failed | missing
    detail: str = ""


def read_corpus(path: Path, only: Iterable[str] = ()) -> list[dict[str, str]]:
    only = set(only)
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["primary"] == "yes"]
    return [r for r in rows if not only or r["fund_code"] in only]


def _meta(row: dict[str, str]) -> ReportMeta | None:
    if not row["period_start"]:
        return None  # detected from the report header, or UnsupportedTemplate
    return ReportMeta(
        row["fund_code"],
        date.fromisoformat(row["period_start"]),
        date.fromisoformat(row["period_end"]),
        ReportKind(row["report_kind"]),
    )


def ingest_corpus(
    session: Session | None,
    store: ObjectStore | None,
    rows: Iterable[dict[str, str]],
    root: Path = ROOT,
    *,
    force: bool = False,
) -> list[Outcome]:
    """Ingest corpus rows. session=None is a dry run: extract and validate only."""
    outcomes = []
    for row in rows:
        code = row["fund_code"]
        pdf = root / row["local_path"]
        if not pdf.is_file():
            outcomes.append(Outcome(code, "missing", str(pdf)))
            continue
        pages = extract_pages(pdf)
        meta = _meta(row)
        try:
            if session is None:
                result = parse_report(pages, meta)
                check = validate_report(result.holdings, result.summary, pages)
                status = "ok" if check.ok and not result.warnings else "needs_review"
                outcomes.append(Outcome(code, "checked", f"{len(result.holdings)} rows, {status}"))
                continue
            # Reject other templates before uploading anything; the full parse runs once, in
            # ingest_baseline. Without a period in corpus.csv it comes from the header.
            check_template(pages) if meta else detect_meta(pages)
        except UnsupportedTemplate as exc:
            outcomes.append(Outcome(code, "unsupported", str(exc)))
            continue

        document, created = _register(session, store, pdf)
        if (
            not created
            and not force
            and any(r.model == BASELINE_MODEL for r in list_runs(session, document.id))
        ):
            outcomes.append(Outcome(code, "skipped", f"document {document.id} already extracted"))
            continue
        try:
            run = ingest_baseline(
                session, document_id=document.id, pages=pages, meta=meta, text_source="pdfplumber"
            )
        except UnsupportedTemplate as exc:  # the right title, but no rows the baseline can read
            outcomes.append(Outcome(code, "unsupported", str(exc)))
            continue
        except ImpossibleWeight as exc:  # one report's problem, not the end of the batch
            outcomes.append(Outcome(code, "failed", str(exc)))
            continue
        detail = f"document {document.id}, {len(run.holdings)} rows, {run.status.value}"
        outcomes.append(Outcome(code, "saved", detail))
    return outcomes


def _register(session: Session, store: ObjectStore, pdf: Path):
    """Upload, then register the PDF (as POST /documents). Returns (document, created).

    Upload first: if it fails, no row points to a missing object. The key is content-addressed,
    so uploading again is harmless, and the same sha256 always gives the same document.
    """
    body = pdf.read_bytes()
    sha256 = hashlib.sha256(body).hexdigest()
    storage_key = storage_key_for(sha256)
    with open(pdf, "rb") as f:
        store.put(storage_key, f, "application/pdf")
    return add_document(
        session,
        sha256=sha256,
        original_filename=pdf.name,
        size_bytes=len(body),
        storage_key=storage_key,
    )


def read_recordings(only: Iterable[str] = (), folder: Path = RECORDED) -> list[dict]:
    only = set(only)
    recordings = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    return [r for r in recordings if not only or r["fund_code"] in only]


def ingest_recordings(
    session: Session | None,
    store: ObjectStore | None,
    recordings: Iterable[dict],
    root: Path = ROOT,
    *,
    force: bool = False,
) -> list[Outcome]:
    """Save recorded LLM runs as extraction runs. session=None is a dry run: replay and check."""
    outcomes = []
    for rec in recordings:
        code = rec["fund_code"]
        pdf = root / rec["pdf_path"]
        if not pdf.is_file():
            outcomes.append(Outcome(code, "missing", str(pdf)))
            continue
        if hashlib.sha256(pdf.read_bytes()).hexdigest() != rec["pdf_sha256"]:
            outcomes.append(Outcome(code, "stale", f"recorded for another version of {pdf.name}"))
            continue
        meta = ReportMeta(
            code,
            date.fromisoformat(rec["period_start"]),
            date.fromisoformat(rec["period_end"]),
            ReportKind(rec["report_kind"]),
        )
        try:  # before touching storage: a stale recording must leave nothing behind
            extraction = extract_with_llm(rec["pages"], meta, RecordedClient(rec))
        except StaleRecording as exc:
            outcomes.append(Outcome(code, "stale", str(exc)))
            continue
        if session is None:
            check = validate_extraction(extraction, rec["pages"], ocr=is_ocr(rec["text_source"]))
            status = "ok" if check.ok else "needs_review"
            outcomes.append(Outcome(code, "checked", f"{len(check.holdings)} rows, {status}"))
            continue
        document, created = _register(session, store, pdf)
        same = [
            r
            for r in list_runs(session, document.id)
            if (r.model, r.prompt_version) == (extraction.model, extraction.prompt_version)
        ]
        if same and not force:
            outcomes.append(
                Outcome(code, "skipped", f"document {document.id} already has this run")
            )
            continue
        try:
            run = ingest_llm(
                session,
                document_id=document.id,
                extraction=extraction,
                pages=rec["pages"],
                text_source=rec["text_source"],
            )
        except ImpossibleWeight as exc:
            outcomes.append(Outcome(code, "failed", str(exc)))
            continue
        detail = f"document {document.id}, {len(run.holdings)} rows, {run.status.value}"
        outcomes.append(Outcome(code, "saved", f"{detail} ({extraction.model})"))
    return outcomes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("funds", nargs="*", help="only these fund codes")
    parser.add_argument("--dry-run", action="store_true", help="no database or object storage")
    parser.add_argument("--force", action="store_true", help="re-extract documents with a run")
    parser.add_argument("--llm", action="store_true", help="load the recorded LLM runs instead")
    args = parser.parse_args()
    rows = read_corpus(ROOT / "data" / "corpus.csv", args.funds)

    if args.dry_run:
        if args.llm:
            outcomes = ingest_recordings(None, None, read_recordings(args.funds))
        else:
            outcomes = ingest_corpus(None, None, rows)
    elif args.llm:
        from sqlalchemy.orm import sessionmaker

        from storage.db import get_engine
        from storage.objects import get_object_store

        with sessionmaker(get_engine())() as session:
            outcomes = ingest_recordings(
                session, get_object_store(), read_recordings(args.funds), force=args.force
            )
    else:
        from sqlalchemy.orm import sessionmaker

        from storage.db import get_engine
        from storage.objects import get_object_store

        with sessionmaker(get_engine())() as session:
            outcomes = ingest_corpus(session, get_object_store(), rows, force=args.force)

    for o in outcomes:
        print(f"{o.fund_code:4} {o.result:11} {o.detail}")
    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.result] = counts.get(o.result, 0) + 1
    print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
