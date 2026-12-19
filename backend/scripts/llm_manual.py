"""Run LLM extraction with a model not behind an API: write the request, record the reply.

Until the LLM provider is decided (advisor's GPU or an API), the model is used by hand: it gets the
exact request the pipeline would send, and its reply is recorded with its provenance. The recorded
file is then replayed through the same code as a live run (extract_with_llm, validate_extraction),
and by tests/extraction/test_recorded_llm.py in every CI run.

Run from backend/:
    uv run python -m scripts.llm_manual request IRF
        -> evaluations/results/manual/IRF/{system.txt, user.txt, schema.json}
    uv run python -m scripts.llm_manual record IRF reply.json --model claude-opus-5-5 --note "..."
        -> tests/recorded/IRF_2026-09__manual_claude-opus-5-5.json, then prints the validation
        result
    The model is stored as "manual/<model>": a run answered by hand must never look like an API run
    in the database or on the review screen (review on #34).
    uv run python -m scripts.llm_manual rerecord [FUND ...]
        -> every recording (or these) rebuilt for the current prompt, with the same reply and
        provenance. For a prompt change that the replies already follow (PROMPT_VERSION bump).
Scanned reports use their stored OCR text (extraction.ocr); the recording says which source it is.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

from extraction.baseline import ReportMeta
from extraction.llm import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    LLMExtraction,
    LLMReport,
    extract_with_llm,
    render_pages,
    validate_extraction,
)
from extraction.llm_client import RecordedClient, request_hashes
from extraction.ocr import is_ocr
from extraction.pdf_text import document_text
from extraction.validation import ValidationResult
from schemas.holding import ReportKind
from scripts.ingest_corpus import read_corpus

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "backend" / "tests" / "recorded"
REQUESTS = ROOT / "backend" / "evaluations" / "results" / "manual"  # git-ignored


def corpus_row(fund_code: str) -> dict[str, str]:
    [row] = read_corpus(ROOT / "data" / "corpus.csv", [fund_code])
    if not row["period_start"]:
        raise SystemExit(f"{fund_code}: period unknown in corpus.csv")
    return row


def write_request(fund_code: str) -> Path:
    row = corpus_row(fund_code)
    pages, _ = document_text(ROOT / row["local_path"])
    out = REQUESTS / fund_code
    out.mkdir(parents=True, exist_ok=True)
    (out / "system.txt").write_text(SYSTEM_PROMPT, encoding="utf-8")
    (out / "user.txt").write_text(render_pages(pages), encoding="utf-8")
    schema = LLMReport.model_json_schema()
    (out / "schema.json").write_text(json.dumps(schema, indent=1), encoding="utf-8")
    return out


def make_recording(
    row: dict[str, str],
    pages: list[str],
    reply: str,
    model: str,
    note: str,
    text_source: str = "pdfplumber",
    *,
    answered: tuple[str, str] | None = None,
) -> dict:
    """The recorded run: the reply with everything needed to replay and audit it.

    prompt_version and request_sha256 are the request the recording replays against (the current
    prompt). recorded_at and answered_prompt_version say when the reply was given and to which
    prompt: for a re-recording (answered = (recorded_at, prompt_version) of the original) they
    keep the original, and rerecorded_at says when it was rebuilt. So "the prompt is frozen" and
    "held-out answered before any label" can be checked from the files alone.
    """
    now = datetime.now(UTC).isoformat(timespec="seconds")
    recorded_at, answered_prompt = answered or (now, PROMPT_VERSION)
    return {
        "fund_code": row["fund_code"],
        "period_start": row["period_start"],
        "period_end": row["period_end"],
        "report_kind": row["report_kind"],
        "pdf_path": row["local_path"],
        "pdf_sha256": row["sha256"],
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "produced_by": note,
        "text_source": text_source,
        "recorded_at": recorded_at,
        "answered_prompt_version": answered_prompt,
        **({"rerecorded_at": now} if answered else {}),
        "request_sha256": request_hashes(
            SYSTEM_PROMPT, render_pages(pages), LLMReport.model_json_schema()
        ),
        "pages": pages,  # the input text, so the run replays without the PDF
        "reply": reply,
    }


def replay(recording: dict) -> tuple[LLMExtraction, ValidationResult]:
    """Run a recorded reply through the same code as a live run."""
    meta = ReportMeta(
        recording["fund_code"],
        date.fromisoformat(recording["period_start"]),
        date.fromisoformat(recording["period_end"]),
        ReportKind(recording["report_kind"]),
    )
    pages = recording["pages"]
    extraction = extract_with_llm(pages, meta, RecordedClient(recording))
    return extraction, validate_extraction(
        extraction, pages, ocr=is_ocr(recording.get("text_source"))
    )


def record(fund_code: str, reply_path: Path, model: str, note: str) -> Path:
    return record_reply(fund_code, reply_path.read_text(encoding="utf-8"), model, note)


def record_reply(
    fund_code: str,
    reply: str,
    model: str,
    note: str,
    *,
    answered: tuple[str, str] | None = None,
    expected: Path | None = None,
) -> Path:
    """Write the recording; with expected, refuse (before writing) if it would go elsewhere."""
    row = corpus_row(fund_code)
    pdf = ROOT / row["local_path"]
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != row["sha256"]:
        raise SystemExit(f"{pdf} does not match its sha256 in corpus.csv")
    model = model if model.startswith("manual/") else f"manual/{model}"
    out = RECORDED / f"{fund_code}_{row['period_start'][:7]}__{model.replace('/', '_')}.json"
    if expected is not None and out != expected:
        raise SystemExit(f"{expected.name} would be written as {out.name}")
    pages, text_source = document_text(pdf)
    recording = make_recording(row, pages, reply, model, note, text_source, answered=answered)
    out.write_text(json.dumps(recording, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def rerecord(funds: list[str]) -> list[Path]:
    """Rebuild recordings for the current prompt: same reply, model and provenance.

    The reply keeps the date and prompt version it was answered with; rerecorded_at is new.
    """
    out = []
    for path in sorted(RECORDED.glob("*.json")):
        old = json.loads(path.read_text(encoding="utf-8"))
        if funds and old["fund_code"] not in funds:
            continue
        answered = (
            old["recorded_at"],
            old.get("answered_prompt_version", old["prompt_version"]),
        )
        out.append(
            record_reply(
                old["fund_code"],
                old["reply"],
                old["model"],
                old["produced_by"],
                answered=answered,
                expected=path,
            )
        )
    return out


def print_check(path: Path) -> None:
    extraction, check = replay(json.loads(path.read_text(encoding="utf-8")))
    print(f"recorded {path.relative_to(ROOT)}")
    print(f"rows: {len(extraction.holdings)}, summary: {extraction.summary is not None}")
    for e in extraction.errors:
        print(f"  error: {e}")
    for i in check.issues:
        print(f"  issue: {i.code} row={i.row_no} {i.message}")
    print("validation: ok" if check.ok else f"validation: {len(check.issues)} issue(s)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    req = sub.add_parser("request", help="write the request for one fund")
    req.add_argument("fund")
    rec = sub.add_parser("record", help="record a reply and replay it")
    rec.add_argument("fund")
    rec.add_argument("reply", type=Path)
    rec.add_argument("--model", required=True)
    rec.add_argument("--note", required=True, help="who produced the reply, and how")
    rerec = sub.add_parser("rerecord", help="rebuild recordings for the current prompt")
    rerec.add_argument("funds", nargs="*")
    args = parser.parse_args()

    if args.command == "request":
        print(f"request written to {write_request(args.fund)}")
        return
    if args.command == "rerecord":
        for path in rerecord(args.funds):
            print_check(path)
        return
    print_check(record(args.fund, args.reply, args.model, args.note))


if __name__ == "__main__":
    main()
