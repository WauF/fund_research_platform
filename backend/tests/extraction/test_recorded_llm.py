"""Recorded LLM runs (tests/recorded/), replayed through the same code as a live run, offline.

Each recording carries its own input text, the request hashes and the raw reply
(scripts/llm_manual.py). A changed prompt, schema or PDF text makes the recording stale: it fails
here and must be recorded again, instead of an old answer passing silently.
"""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from extraction import llm
from extraction.baseline import parse_report
from extraction.llm_client import RecordedClient, StaleRecording
from extraction.pdf_text import document_text
from schemas.holding import Holding
from scripts import llm_manual
from scripts.llm_manual import replay
from tests.extraction.test_baseline import IRF_META, IRF_PAGES

ROOT = Path(__file__).parents[3]
RECORDED = Path(__file__).parents[1] / "recorded"
RECORDINGS = sorted(RECORDED.glob("*.json"))


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_there_is_a_recorded_run():
    assert RECORDINGS, "no recorded LLM run in tests/recorded/"


# Runs whose report itself does not add up: validation must flag exactly this, every time.
EXPECTED_ISSUES = {
    # EIB prints the weight of its ters repo and two TPP rows as a fraction (0,4365246724) in a
    # column of percentages (%0,18): read as percent they are 100x too small, and so is the sum.
    "EIB_2026-09__manual_claude-opus-5-5": [
        ("weight_value_mismatch", 39),
        ("weight_value_mismatch", 40),
        ("weight_value_mismatch", 41),
        ("weights_mismatch", None),
    ],
    # ZBJ's table lists 97.82% of its own portfolio value: the printed row percentages add up to
    # 97.822688 and no printed line is left out (checked against the page image).
    "ZBJ_2026-09__manual_claude-opus-5-5": [("holdings_value_mismatch", None)],
    # The Astra template (EID, PGD, like EIB) prints the TPP row's weight as a fraction
    # (0,047745793) in a column of percentages. EID's ZPLIB is an ETF whose KAP code the report
    # does not print, so look-through stops there.
    "EID_2026-09__manual_claude-opus-5-5": [
        ("fund_code_missing", 21),
        ("weight_value_mismatch", 23),
        ("weights_mismatch", None),
    ],
    "PGD_2026-09__manual_claude-opus-5-5": [("weight_value_mismatch", 27)],
    # GPB's PDF text runs the value of its lease certificate into the next column
    # ("15,439,556.31100.00%"), so the value is not a separate number in the quote.
    "GPB_2026-09__manual_claude-opus-5-5": [("value_not_in_quote", 116)],
    # NJR is scanned: the OCR text misreads a weight (1,17 as "117"), so that row cannot be
    # converted and the rows no longer add up; it also misreads an ISIN check digit
    # (TRD190728116). Its NPTLRF ETF has no KAP fund code in the report. All caught, none guessed.
    "NJR_2026-09__manual_claude-opus-5-5": [
        ("fund_code_missing", 35),
        ("isin_check_digit", 39),
        ("row_not_extracted", None),  # AYTEMİZ
        ("holdings_value_mismatch", None),
        ("extraction_error", None),
    ],
    # NLK (scanned) lists its EUR cash (1.000.303.199,77) in the portfolio table, but counts it
    # under HAZIR DEĞERLER: the table's own total leaves it out, so the rows are 20% over.
    "NLK_2026-09__manual_claude-opus-5-5": [
        ("holdings_value_mismatch", None),
        ("weights_mismatch", None),
    ],
    # GTM prints no weight at all on one MPARK lot (42.610,50 TL): with an unknown basis the
    # weight is not derived, so the row is reported, not guessed.
    "GTM_2026-09__manual_claude-opus-5-5": [
        ("row_not_extracted", None),  # the MPARK lot without a ratio
        ("extraction_error", None),
    ],
}
# Rows the code could not convert: a number the OCR text misread (NJR) or the report left out (GTM).
EXPECTED_ERRORS = {
    "NJR_2026-09__manual_claude-opus-5-5": 1,
    "GTM_2026-09__manual_claude-opus-5-5": 1,
}


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recording_replays_and_validates(path):
    recording = load(path)
    assert recording["produced_by"] and recording["model"] and recording["pdf_sha256"]
    # Every run here was answered by hand: the database and the review screen must say so.
    assert recording["model"].startswith("manual/"), recording["model"]
    extraction, check = replay(recording)
    assert len(extraction.errors) == EXPECTED_ERRORS.get(path.stem, 0), extraction.errors
    assert extraction.holdings, "the reply converted to no rows"
    assert [(i.code, i.row_no) for i in check.issues] == EXPECTED_ISSUES.get(path.stem, [])


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recorded_input_is_the_pdf_text_today(path):
    """The replay hashes the pages stored in the recording; this ties them to the real PDF.

    If the PDF, the text extraction (extraction/pdf_text.py) or the stored OCR text of a scanned
    PDF (extraction/ocr.py) changes, the recording is stale.
    """
    recording = load(path)
    pdf = ROOT / recording["pdf_path"]
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == recording["pdf_sha256"]
    pages, source = document_text(pdf)
    assert pages == recording["pages"], f"{path.name} is stale: record it again"
    assert recording["text_source"] == source


def test_irf_recording_matches_the_baseline():
    """Same rows as the rule-based baseline: quote, value, FPD weight, ISIN, fund code."""
    extraction, _ = replay(load(RECORDED / "IRF_2026-09__manual_claude-opus-5-5.json"))
    baseline = parse_report(IRF_PAGES, IRF_META)

    def key(h):
        return (h.quote, h.value, h.weight, h.weight_basis, h.isin, h.held_fund_code, h.asset_type)

    assert [key(h) for h in extraction.holdings] == [key(h) for h in baseline.holdings]
    s, b = extraction.summary, baseline.summary
    assert (s.portfolio_value, s.total_value, s.liabilities) == (
        b.portfolio_value,
        b.total_value,
        b.liabilities,
    )


def test_recording_is_stale_when_the_prompt_changes():
    recording = load(RECORDED / "IRF_2026-09__manual_claude-opus-5-5.json")
    client = RecordedClient(recording)
    with pytest.raises(StaleRecording, match="system"):
        client.complete_json("a different prompt", "=== PAGE 1 ===\n", {})


def test_a_row_that_cannot_be_converted_says_why_in_one_line():
    # Shown on the review screen as is: no multi-line Pydantic dump, no docs URL (rehearsal 30.11).
    [path] = RECORDED.glob("NJR_2026-09__*.json")
    extraction, _ = replay(load(path))
    [error] = extraction.errors
    assert "\n" not in error and "pydantic.dev" not in error
    assert error.endswith(
        "not converted: weight: input should be less than or equal to 1 (read 1.17)"
    )


# --- provenance: when a reply was given, and to which prompt (#40 reviews) -----------------------

HELD_OUT = ("GPB", "PGD", "PPI")


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recording_says_when_and_to_which_prompt_it_was_answered(path):
    recording = load(path)
    assert recording["recorded_at"] and recording["answered_prompt_version"]
    if "rerecorded_at" in recording:
        # Rebuilt for a newer prompt: the reply is older than the rebuild, never the other way.
        assert recording["recorded_at"] < recording["rerecorded_at"]
        assert recording["answered_prompt_version"] < recording["prompt_version"]
    else:
        assert recording["answered_prompt_version"] == recording["prompt_version"]


def test_held_out_runs_answered_the_frozen_prompt():
    for code in HELD_OUT:
        [path] = RECORDED.glob(f"{code}_*.json")
        recording = load(path)
        assert recording["answered_prompt_version"] == llm.PROMPT_VERSION, code
        assert "rerecorded_at" not in recording, code


@pytest.fixture
def recorded_copy(tmp_path, monkeypatch):
    """IRF's recording in a scratch folder that llm_manual writes to instead of tests/recorded/."""
    [source] = RECORDED.glob("IRF_2026-09__*.json")
    monkeypatch.setattr(llm_manual, "RECORDED", tmp_path)
    return source, tmp_path


def test_rerecord_keeps_when_and_to_what_the_reply_was_given(recorded_copy):
    source, folder = recorded_copy
    (folder / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    before = load(source)

    [path] = llm_manual.rerecord(["IRF"])

    after = load(path)
    assert (after["recorded_at"], after["answered_prompt_version"], after["reply"]) == (
        before["recorded_at"],
        before["answered_prompt_version"],
        before["reply"],
    )
    assert after["rerecorded_at"] > before["rerecorded_at"]
    assert after["prompt_version"] == llm.PROMPT_VERSION


def test_rerecord_refuses_a_misnamed_recording_before_writing(recorded_copy):
    source, folder = recorded_copy
    wrong = folder / "IRF_2026-09__wrong-name.json"
    wrong.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(SystemExit, match="would be written as"):
        llm_manual.rerecord(["IRF"])

    assert [p.name for p in folder.iterdir()] == [wrong.name]


def test_a_conversion_error_does_not_print_a_whole_row():
    with pytest.raises(ValidationError) as caught:
        Holding.model_validate({"name": "x" * 200})  # a whole-row error: input is the dict
    reason = llm._reason(caught.value)
    assert "\n" not in reason and "x" * 50 not in reason
