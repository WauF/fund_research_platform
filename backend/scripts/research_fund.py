"""Research a fund from its code: find its report on KAP, extract it, then follow its sub-funds.

Run from backend/ with the stack up (POSTGRES_* and S3_* as in .env):
    uv run python -m scripts.research_fund IRF                      # the newest report
    uv run python -m scripts.research_fund IRF --as-of 2026-10-02   # the report closest to a date
    uv run python -m scripts.research_fund IRF --list               # only list KAP's reports

Requests to KAP are sequential and at least --delay seconds apart (decision 0015). PDFs that are
already stored, or in data/raw/ (data/corpus.csv), are not downloaded. Running again resumes: only
what is missing is fetched or extracted. A live LLM is used for other templates when LLM_BASE_URL
and LLM_MODEL are set (environment or .env); without one, those funds are reported as needs_llm and
extracted by the next run that has one. What each LLM run cost is in data/llm_runs.jsonl. Scanned
reports need `tesseract`.
Exit code 1 if the root fund has no extracted report, or KAP refused a request.
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import sys
from datetime import date
from pathlib import Path

from extraction.llm_client import LLMNotConfigured, OpenAICompatibleClient
from research.chain import (
    CUTOFF,
    MAX_FUNDS,
    KnownFile,
    Outcome,
    Research,
    research_fund,
    research_lock,
)
from research.kap import MIN_DELAY, KapClient, KapError
from scripts.ingest_corpus import ROOT, read_recordings

BUSY = "another research is running; try again when it is done"
CACHE = ROOT / "data" / "kap_cache"  # git-ignored
LLM_LOG = ROOT / "data" / "llm_runs.jsonl"  # git-ignored


def corpus_files(root: Path = ROOT) -> dict[str, KnownFile]:
    """KAP file id -> what data/corpus.csv knows; with a path if the PDF is here and unchanged."""
    path = root / "data" / "corpus.csv"
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["kap_url"]]
    files = {}
    for row in rows:
        pdf = root / row["local_path"]
        here = pdf.is_file() and hashlib.sha256(pdf.read_bytes()).hexdigest() == row["sha256"]
        file_id = row["kap_url"].rsplit("/", 1)[1]
        files[file_id] = KnownFile(row["sha256"], pdf if here else None)
    return files


def list_reports(kap: KapClient, fund_code: str) -> None:
    for r in kap.reports(fund_code):
        print(
            f"{r.period_start} .. {r.period_end}  {r.report_kind.value:8} "
            f"{r.revision.value:10}  published {r.published_at:%Y-%m-%d %H:%M}  {r.url}"
        )


def print_result(result: Research) -> None:
    print(f"\n{result.root}, reference date {result.reference_date or 'unknown'}")
    for s in result.steps:
        period = f"{s.report.period_end}" if s.report else "-"
        new = "new" if s.new else ""
        detail = s.detail[:110]
        print(f"  {s.fund_code:6}{s.weight:9.3%}  {period:10}  {s.outcome:12} {new:4}{detail}")
    counts = {o: n for o in Outcome if (n := sum(s.outcome is o for s in result.steps))}
    print("\n" + ", ".join(f"{o.value}: {n}" for o, n in counts.items()), end="")
    print(f"; {len(result.below_cutoff)} funds below the cut-off; {result.requests} KAP requests")
    if result.refused:
        print(f"stopped fetching: {result.refused}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fund", help="KAP fund code, e.g. IRF")
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="research the report closest to this date. The exposure screen still shows the fund's"
        " newest stored report until it can be asked for a date (issue #67)",
    )
    parser.add_argument("--cutoff", type=float, default=CUTOFF)
    parser.add_argument("--max-funds", type=int, default=MAX_FUNDS)
    parser.add_argument("--delay", type=float, default=3.0, help="seconds between KAP requests")
    parser.add_argument("--list", action="store_true", help="list the fund's reports and stop")
    args = parser.parse_args()
    if not args.delay >= MIN_DELAY:
        parser.error(f"--delay must be at least {MIN_DELAY:g} second (decision 0015)")

    # One process at a time on this machine, --list too: the delay is per client. research_lock
    # does the same across machines that share the database.
    CACHE.mkdir(parents=True, exist_ok=True)
    lock = open(CACHE / "lock", "w")  # noqa: SIM115 - held until the process ends
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(BUSY, file=sys.stderr)
        return 1
    kap = KapClient(CACHE, delay=args.delay)
    fund = args.fund.strip().upper()
    if args.list:
        try:
            list_reports(kap, fund)
        except KapError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0

    from sqlalchemy.orm import sessionmaker

    from storage.db import get_engine
    from storage.objects import get_object_store

    try:
        llm = OpenAICompatibleClient.if_configured()
    except LLMNotConfigured as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"LLM: {llm.model}" if llm else "LLM: none; other templates will wait as needs_llm")
    engine = get_engine()
    with research_lock(engine) as free, sessionmaker(engine)() as session:
        if not free:
            print(BUSY, file=sys.stderr)
            return 1
        result = research_fund(
            session,
            get_object_store(),
            kap,
            fund,
            as_of=args.as_of,
            cutoff=args.cutoff,
            max_funds=args.max_funds,
            llm=llm,
            recordings=read_recordings(),
            known_files=corpus_files(),
            llm_log=LLM_LOG,
            progress=lambda code, stage: print(f"{code:6} {stage} ...", flush=True),
        )
    print_result(result)
    return 1 if result.refused or not result.reference_date else 0


if __name__ == "__main__":
    sys.exit(main())
