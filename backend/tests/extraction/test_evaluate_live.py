"""The live source of scripts/evaluate_extraction.py, without the network.

The real model is replaced by the recorded IRF reply (RecordedClient), so the whole path runs:
the real PDF from data/raw/, the period from data/corpus.csv, extraction, scoring against gold.
"""

import json
from pathlib import Path

from extraction.baseline import parse_report
from extraction.evaluate import GoldRow, score
from extraction.llm import PROMPT_VERSION
from extraction.llm_client import RecordedClient
from scripts.evaluate_extraction import as_dict, predicted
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
    run = predicted("live", "IRF", client=RecordedClient(recording))
    assert run.label == recording["model"]
    s = score(run.holdings, gold_from_baseline())
    assert (s.f1, s.correct, s.gold_rows) == (1.0, 23, 23)


def test_live_result_keeps_the_raw_output_and_validation():
    # evaluations/README.md: live results keep the raw output. The written JSON must also say
    # which prompt produced it and whether the run passed validation.
    recording = irf_recording()
    run = predicted("live", "IRF", client=RecordedClient(recording))
    out = json.loads(json.dumps(as_dict("IRF", run, score(run.holdings, gold_from_baseline()))))
    assert out["raw_output"] == recording["reply"]
    assert out["prompt_version"] == PROMPT_VERSION
    assert out["model"] == recording["model"]
    assert out["extraction_errors"] == []
    assert (out["validation_ok"], out["validation_issues"]) == (True, [])


def test_a_run_that_fails_validation_says_so_even_when_it_matches_gold():
    # Every field matches gold, but row 1's quote is not in the PDF: F1 stays 1.0, so only the
    # validation part of the result shows that the run can't be trusted.
    recording = irf_recording()
    reply = json.loads(recording["reply"])
    reply["rows"][0]["quote"] = "this line is not in the report"
    recording = recording | {"reply": json.dumps(reply, ensure_ascii=False)}
    run = predicted("live", "IRF", client=RecordedClient(recording))
    out = as_dict("IRF", run, score(run.holdings, gold_from_baseline()))
    assert out["f1"] == 1.0
    assert out["validation_ok"] is False
    issues = {(i["code"], i["row_no"]) for i in out["validation_issues"]}
    assert issues == {("quote_not_found", 1), ("value_not_in_quote", 1)}


def test_a_row_the_code_could_not_convert_is_in_the_result():
    recording = irf_recording()
    reply = json.loads(recording["reply"])
    reply["rows"][0]["value_text"] = "not a number"
    recording = recording | {"reply": json.dumps(reply, ensure_ascii=False)}
    run = predicted("live", "IRF", client=RecordedClient(recording))
    out = as_dict("IRF", run, score(run.holdings, gold_from_baseline()))
    assert len(out["extraction_errors"]) == 1
    assert out["validation_ok"] is False
    assert "extraction_error" in {i["code"] for i in out["validation_issues"]}


def test_baseline_results_have_no_llm_fields():
    run = predicted("baseline", "IRF")
    out = as_dict("IRF", run, score(run.holdings, gold_from_baseline()))
    assert not {"raw_output", "prompt_version", "validation_issues"} & out.keys()


def test_live_source_skips_a_report_without_a_period(monkeypatch):
    # A corpus row without a period: a live run could not be placed in time. Built here, not
    # taken from data/corpus.csv, whose rows get their periods filled in (FGS did, #38).
    row = {"fund_code": "XYZ", "period_start": "", "period_end": "", "report_kind": "weekly",
           "local_path": "data/raw/IRF/IRF_2026-09.pdf"}  # fmt: skip
    monkeypatch.setattr("scripts.evaluate_extraction.read_corpus", lambda path, funds: [row])
    assert predicted("live", "XYZ", client=RecordedClient(irf_recording())) is None
