"""Scanned reports: the stored OCR text stands in for the missing text layer, and only for the PDF
it was made from. No Tesseract needed: these tests read the stored text (extraction/ocr.py)."""

import json
import shutil
from pathlib import Path

import pytest

from extraction.ocr import OCRMismatch, ocr_path
from extraction.pdf_text import NeedsOCR, document_text, extract_pages

RAW = Path(__file__).resolve().parents[3] / "data" / "raw"
NJR = RAW / "NJR" / "NJR_2026-09.pdf"


def test_a_pdf_with_text_uses_its_own_text():
    pages, source = document_text(RAW / "IRF" / "IRF_2026-09.pdf")
    assert source == "pdfplumber"
    assert "BGP-AK PORTFÖY" in pages[0]


def test_a_scanned_pdf_uses_its_stored_ocr_text():
    assert not any(extract_pages(NJR))  # no text layer at all
    pages, source = document_text(NJR)
    assert source.startswith("ocr: tesseract") and source.endswith("tur, 300 dpi")
    assert len(pages) == 4
    # The fund's own ISIN lines, read from the page images.
    assert "TRSNURLK2619" in pages[0]


def test_a_scanned_pdf_without_ocr_text_is_refused(tmp_path):
    pdf = tmp_path / "NJR" / NJR.name
    pdf.parent.mkdir()
    shutil.copy(NJR, pdf)
    with pytest.raises(NeedsOCR):
        document_text(pdf)


def test_ocr_text_of_another_pdf_version_is_refused(tmp_path):
    # A re-published report must be OCR'd again: the old text would silently stand in for it.
    pdf = tmp_path / "NJR" / NJR.name
    pdf.parent.mkdir()
    pdf.write_bytes(NJR.read_bytes() + b"\n%changed")
    ocr_path(pdf).parent.mkdir()
    shutil.copy(ocr_path(NJR), ocr_path(pdf))
    with pytest.raises(OCRMismatch):
        document_text(pdf)


def test_stored_ocr_records_how_it_was_made():
    record = json.loads(ocr_path(NJR).read_text(encoding="utf-8"))
    assert {"pdf_sha256", "engine", "lang", "dpi", "psm", "pages"} <= record.keys()
