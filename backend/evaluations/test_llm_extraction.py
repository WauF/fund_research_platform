"""Live LLM extraction, scored against the checked gold set (success criterion 1).

Run by hand only (see README.md):
    LLM_BASE_URL=... LLM_API_KEY=... LLM_MODEL=... \
    uv run pytest evaluations --force-enable-socket -m extraction
One model call per gold report, on the report's real page text, scored with the same code as the
baseline and the recorded runs (scripts/evaluate_extraction.py, extraction/evaluate.py). Writes
the score, every mistake, the raw output, prompt version, extraction errors and validation issues
to evaluations/results/live_<FUND>_<model>.json.
Gold files with draft rows (TASLAK) are not used: their score would not be an accuracy number.
"""

from __future__ import annotations

import json
import os

import pytest

from extraction.evaluate import read_gold, score
from scripts.evaluate_extraction import GOLD, HELD_OUT, RESULTS, as_dict, predicted


def checked_gold_funds() -> list[str]:
    funds = []
    for path in sorted(GOLD.glob("*_2026-09.csv")):
        if path.name.split("_")[0] in HELD_OUT:
            continue  # scored once, by scripts.final_evaluation, when the rules are frozen
        if "summary" not in path.name and all(not g.draft for g in read_gold(path)):
            funds.append(path.name.split("_")[0])
    return funds


@pytest.mark.extraction
@pytest.mark.skipif(not os.environ.get("LLM_MODEL"), reason="LLM_MODEL is not set")
@pytest.mark.parametrize("fund", checked_gold_funds())
def test_live_extraction_against_gold(fund: str) -> None:
    run = predicted("live", fund)
    assert run is not None, f"{fund}: no period in data/corpus.csv"
    s = score(run.holdings, read_gold(GOLD / f"{fund}_2026-09.csv"))

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"live_{fund}_{run.label.replace('/', '_')}.json"
    out.write_text(json.dumps(as_dict(fund, run, s), ensure_ascii=False, indent=1), "utf-8")
    # Validation issues don't fail the test: some reports print their own errors, and those are
    # flagged on purpose (TPC row 6). They are in the result file and in the message below.
    issues = [i.code for i in run.validation.issues]
    # Draft target from the presentation (criterion 1); fixed after the pilot.
    assert s.f1 >= 0.95, f"{fund}: F1 {s.f1:.3f}, validation issues {issues}, see {out.name}"
