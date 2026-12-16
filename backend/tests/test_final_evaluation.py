"""The final accuracy command: nothing is skipped silently, and held-out waits for its rules."""

import json
import shutil

import pytest

from extraction.evaluate import read_gold
from scripts import final_evaluation as fe
from scripts.final_evaluation import Prediction, check_ready, evaluate, pooled, score_prediction

ROOT = fe.ROOT


def irf_gold():
    return read_gold(ROOT / "data/gold/IRF_2026-09.csv")


def irf_baseline() -> Prediction:
    [row] = fe.read_corpus(ROOT / "data/corpus.csv", ["IRF"])
    return fe.run_baseline(row, ROOT)


@pytest.mark.parametrize("status", ["unsupported", "failed", "no_run"])
def test_an_unread_report_costs_all_its_rows(status):
    good, _ = score_prediction(irf_baseline(), irf_gold())
    none, _ = score_prediction(Prediction(status, [], []), irf_gold())
    assert (none.f1, none.gold_rows, none.predicted_rows) == (0.0, 23, 0)
    total = pooled([good, none])
    assert (total.precision, total.recall) == (1.0, 0.5)
    assert good.gold_rows == 23  # pooling does not change its parts


def test_the_pipeline_uses_the_model_only_where_the_rules_cannot_read():
    rows = {r["fund_code"]: r for r in fe.read_corpus(ROOT / "data/corpus.csv")}
    irf = fe.predict_all(rows["IRF"], ROOT, None)
    assert irf["pipeline"].model == "baseline"
    eib = fe.predict_all(rows["EIB"], ROOT, None)
    assert eib["baseline"].status == "unsupported"
    assert eib["pipeline"].model == eib["llm"].model == "manual/claude-opus-5-5"


def test_a_model_that_fails_is_a_result_not_a_crash():
    class Broken:
        model = "broken"

        def complete_json(self, *_):
            raise TimeoutError("300 s")

    class Nonsense(Broken):
        def complete_json(self, *_):
            return "sorry"

    [row] = fe.read_corpus(ROOT / "data/corpus.csv", ["IRF"])
    for client in (Broken(), Nonsense()):
        p = fe.run_llm(row, ROOT, client)
        assert p.status == "failed" and p.detail


def test_quotes_that_are_not_in_the_report_count_against_the_score():
    p = irf_baseline()
    p.issues.append({"code": "quote_not_found", "message": "", "row_no": 4})
    s, bad = score_prediction(p, irf_gold())
    assert (s.correct, bad) == (22, {4})


def test_development_result_names_every_input(monkeypatch):
    monkeypatch.setitem(fe.SETS, "development", ("IRF",))
    result = evaluate("development")
    [report] = result["reports"]
    assert report["pdf_sha256"].startswith("60185d8b") and len(report["gold_sha256"]) == 64
    assert len(result["commit"]) == 40 and len(result["rules_sha256"]) == 64
    assert report["runs"]["llm"]["raw_output_sha256"]
    assert set(result["total"]) == {"baseline", "llm", "pipeline"}
    json.dumps(result)
    assert "| IRF | baseline | ok | 23/23 |" in fe.table(result)


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """A repo where the held-out set is one labelled report and the rules are frozen."""
    monkeypatch.setitem(fe.SETS, "held-out", ("IRF",))
    for part in ("data/gold/IRF_2026-09.csv", "data/corpus.csv", str(fe.RULES)):
        (tmp_path / part).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / part, tmp_path / part)
    rules = tmp_path / fe.RULES
    text = rules.read_text(encoding="utf-8")
    start = text.index("- **Donduruldu:** ")
    end = text.index("\n", start)
    rules.write_text(f"{text[:start]}- **Donduruldu:** 2026-12-28{text[end:]}", encoding="utf-8")
    return tmp_path


def test_held_out_is_scored_when_everything_is_in_place(ready):
    check_ready("held-out", ready, dirty="")


def test_held_out_waits_for_frozen_rules(ready):
    shutil.copy(ROOT / fe.RULES, ready / fe.RULES)
    frozen = fe.FROZEN.search((ROOT / fe.RULES).read_text(encoding="utf-8"))
    if frozen:
        pytest.skip("the rules are frozen now")
    with pytest.raises(SystemExit, match="not frozen"):
        check_ready("held-out", ready, dirty="")


def test_held_out_waits_for_labels_and_a_clean_checkout(ready):
    with pytest.raises(SystemExit, match="uncommitted"):
        check_ready("held-out", ready, dirty=" M backend/x.py")
    gold = ready / "data/gold/IRF_2026-09.csv"
    gold.write_text(
        gold.read_text(encoding="utf-8").replace("portfolio,-", "portfolio,TASLAK", 1),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="1 TASLAK"):
        check_ready("held-out", ready, dirty="")
    gold.unlink()
    with pytest.raises(SystemExit, match="no labels"):
        check_ready("held-out", ready, dirty="")
