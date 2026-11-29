"""The live source of scripts/evaluate_extraction.py, without the network.

The real model is replaced by the recorded IRF reply (RecordedClient), so the whole path runs:
the real PDF from data/raw/, the period from data/corpus.csv, extraction, scoring against gold.
"""

import json
from pathlib import Path

from extraction.baseline import parse_report
from extraction.evaluate import GoldRow, score
from extraction.llm_client import RecordedClient
from scripts.evaluate_extraction import predicted
from tests.extraction.test_baseline import IRF_META, IRF_PAGES

RECORDED = Path(__file__).parents[1] / "recorded"


def irf_recording() -> dict:
    [path] = RECORDED.glob("IRF_2026-09__*.json")
    return json.loads(path.read_text(encoding="utf-8"))


def gold_from_baseline() -> list[GoldRow]:
    return [
        GoldRow(
            row_no=h.row_no, name=h.name, isin=h.isin, instrument_code=h.instrument_code,
            currency=h.currency, value=h.value, weight=h.weight,
            weight_basis=h.weight_basis.value, asset_type=h.asset_type.value,
            held_fund_code=h.held_fund_code, draft=False,
        )
        for h in parse_report(IRF_PAGES, IRF_META).holdings
    ]  # fmt: skip


def test_live_source_extracts_the_real_pdf_and_scores_it():
    recording = irf_recording()
    holdings, model = predicted("live", "IRF", client=RecordedClient(recording))
    assert model == recording["model"]
    s = score(holdings, gold_from_baseline())
    assert (s.f1, s.correct, s.gold_rows) == (1.0, 23, 23)


def test_live_source_skips_a_report_without_a_period(monkeypatch):
    # A corpus row without a period: a live run could not be placed in time. Built here, not
    # taken from data/corpus.csv, whose rows get their periods filled in (FGS did, #38).
    row = {"fund_code": "XYZ", "period_start": "", "period_end": "", "report_kind": "weekly",
           "local_path": "data/raw/IRF/IRF_2026-09.pdf"}  # fmt: skip
    monkeypatch.setattr("scripts.evaluate_extraction.read_corpus", lambda path, funds: [row])
    assert predicted("live", "XYZ", client=RecordedClient(irf_recording())) is None
