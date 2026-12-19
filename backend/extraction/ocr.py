"""OCR for scanned KAP reports (NJR, NLK): page images to text with Tesseract.

A scanned PDF has no text layer, so pdfplumber returns empty pages (pdf_text.is_scanned). OCR is
run once, by hand, and its text is stored next to the PDF in data/raw/<CODE>/ocr/<stem>.json with
the PDF's sha256 and the engine settings. From then on that stored text *is* the document text:
the LLM request is built from it, quotes are validated against it and recordings carry it. So
tests and CI never need Tesseract, and a run can always be checked against exactly what was read.

OCR text can be wrong (a misread digit). That is caught the same way as an LLM misreading:
values must appear in the quote, rows must add up to the report's own totals (validation).

Run from backend/ (needs `tesseract` with the Turkish data and poppler's `pdftoppm`):
    uv run python -m extraction.ocr NJR NLK
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

DPI = 300
LANG = "tur"
PSM = 6  # one uniform block of text: keeps each table row on one line


class OCRMismatch(Exception):
    """The stored OCR text belongs to another version of the PDF."""


def is_ocr(text_source: str | None) -> bool:
    """Was a run's text read by OCR? text_source is 'pdfplumber' or 'ocr: <engine>'."""
    return (text_source or "").startswith("ocr")


def ocr_path(pdf: Path) -> Path:
    return pdf.parent / "ocr" / f"{pdf.stem}.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tesseract_version() -> str:
    out = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, check=True)
    return out.stdout.splitlines()[0].strip()


def run_ocr(pdf: Path) -> list[str]:
    """Text of each page, read from 300 dpi page images."""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", str(DPI), "-png", str(pdf), f"{tmp}/page"], check=True)
        images = sorted(Path(tmp).glob("page-*.png"), key=lambda p: int(p.stem.split("-")[1]))
        return [
            subprocess.run(
                ["tesseract", str(img), "-", "-l", LANG, "--psm", str(PSM)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.rstrip()
            for img in images
        ]


def write_ocr(pdf: Path) -> Path:
    out = ocr_path(pdf)
    out.parent.mkdir(exist_ok=True)
    record = {
        "pdf": pdf.name,
        "pdf_sha256": _sha256(pdf),
        "engine": tesseract_version(),
        "lang": LANG,
        "dpi": DPI,
        "psm": PSM,
        "pages": run_ocr(pdf),
    }
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def read_ocr(pdf: Path) -> dict | None:
    """The stored OCR record for this PDF, or None if it was never OCR'd.

    Raises OCRMismatch if the PDF changed since: stale text must never stand in for a document.
    """
    path = ocr_path(pdf)
    if not path.exists():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["pdf_sha256"] != _sha256(pdf):
        raise OCRMismatch(f"{path} was made from another version of {pdf.name}")
    return record


def main() -> None:
    from scripts.ingest_corpus import read_corpus

    root = Path(__file__).resolve().parents[2]
    for row in read_corpus(root / "data" / "corpus.csv", sys.argv[1:]):
        out = write_ocr(root / row["local_path"])
        pages = json.loads(out.read_text(encoding="utf-8"))["pages"]
        print(f"{row['fund_code']:4} {len(pages)} pages, {sum(map(len, pages))} chars -> {out}")


if __name__ == "__main__":
    main()
