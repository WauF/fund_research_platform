"""The final accuracy command: nothing is skipped silently, and held-out waits for its rules."""

import json
import re
import shutil
from decimal import Decimal

import pytest

from extraction.evaluate import read_gold
from schemas.holding import WeightBasis
from scripts import evaluate_extraction
from scripts import final_evaluation as fe
from scripts.final_evaluation import Prediction, check_ready, evaluate, pooled, score_prediction
from scripts.gold_spot_check import main as spot_check
from scripts.gold_spot_check import rows_to_check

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


def freeze(rules, on="2026-12-28", status="kabul edildi (Akif, Yusuf, Ahmet)") -> None:
    text = (ROOT / fe.RULES).read_text(encoding="utf-8")
    text = re.sub(r"- \*\*Durum:\*\* .*", f"- **Durum:** {status}", text)
    text = re.sub(r"- \*\*Donduruldu:\*\* .*", f"- **Donduruldu:** {on}", text)
    rules.write_text(text, encoding="utf-8")


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """A repo where the held-out set is one labelled, checked report and the rules are frozen."""
    monkeypatch.setitem(fe.SETS, "held-out", ("IRF",))
    for part in ("data/gold/IRF_2026-09.csv", "data/corpus.csv", str(fe.RULES)):
        (tmp_path / part).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / part, tmp_path / part)
    freeze(tmp_path / fe.RULES)
    assert spot_check(["IRF", "--ok", "--by", "Ahmet"], tmp_path) == 0
    return tmp_path


def test_held_out_is_scored_when_everything_is_in_place(ready):
    check_ready("held-out", ready, dirty="")


def test_held_out_waits_for_frozen_rules(ready):
    """As the file was before anybody agreed to it."""
    freeze(ready / fe.RULES, "— (tarih buraya yazılır)", "taslak, ekibin onayı bekleniyor")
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


# --- Astra's review -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("on", "status"),
    [("2026-99-99", "kabul edildi"), ("—", "kabul edildi"), ("2026-12-28", "taslak")],
)
def test_a_draft_or_a_date_that_is_none_is_not_frozen(ready, on, status):
    freeze(ready / fe.RULES, on, status)
    with pytest.raises(SystemExit, match="not frozen"):
        check_ready("held-out", ready, dirty="")


def test_an_empty_label_file_is_no_label_file(ready):
    """Its rows would vanish from the pooled recall and make the score better."""
    gold = ready / "data/gold/IRF_2026-09.csv"
    gold.write_text(gold.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="no labels"):
        check_ready("held-out", ready, dirty="")


def test_a_file_changed_after_the_second_persons_check_needs_a_new_one(ready):
    gold = ready / "data/gold/IRF_2026-09.csv"
    changed = gold.read_text(encoding="utf-8").replace("977400.00", "977401.00")
    gold.write_text(changed, encoding="utf-8")
    with pytest.raises(SystemExit, match="no second person"):
        check_ready("held-out", ready, dirty="")


def test_the_labeller_cannot_be_the_second_person(tmp_path):
    (tmp_path / "data/gold").mkdir(parents=True)
    path = tmp_path / "data/gold/TPC_2026-09.csv"
    shutil.copy(ROOT / "data/gold/TPC_2026-09.csv", path)
    with pytest.raises(SystemExit, match="second person"):
        spot_check(["TPC", "--ok", "--by", "Akif"], tmp_path)
    _, rows = rows_to_check(path)
    assert len(rows) == 5 and rows == rows_to_check(path)[1]


def test_the_old_command_leaves_held_out_alone(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["evaluate_extraction", "recorded", "GPB", "PPI"])
    monkeypatch.setattr(evaluate_extraction, "predicted", lambda *a: pytest.fail("scored"))
    monkeypatch.setattr(evaluate_extraction, "RESULTS", ROOT / "backend/evaluations/results")
    evaluate_extraction.main()
    assert "only scripts.final_evaluation scores it" in capsys.readouterr().out


def test_an_answer_for_another_pdf_is_not_used():
    [row] = fe.read_corpus(ROOT / "data/corpus.csv", ["IRF"])
    assert fe.run_llm(row, ROOT, None).status == "ok"
    other = row | {"local_path": "data/raw/TPC/TPC_2026-09.pdf"}
    assert fe.run_llm(other, ROOT, None).status == "no_run"


def test_weights_on_another_base_make_the_target_unmeasurable():
    """F1 1.000 with every weight wrong and none of them compared."""
    p = irf_baseline()
    wrong = {"weight_basis": WeightBasis.TOTAL, "weight": Decimal("0.99")}
    p.holdings = [h.model_copy(update=wrong) for h in p.holdings]
    s, _ = score_prediction(p, irf_gold())
    assert (s.f1, s.basis_mismatches, s.weights_printed) == (1.0, 23, 23)
    assert fe.weight_target(s) == "not measurable"
    good, _ = score_prediction(irf_baseline(), irf_gold())
    assert fe.weight_target(good) == "met"
    assert fe.weight_target(pooled([good, s])) == "not measurable"


def test_a_quote_has_to_show_the_value():
    p = irf_baseline()
    first = p.holdings[0]
    p.holdings[0] = first.model_copy(update={"quote": "TL"})  # on every page
    s, bad = score_prediction(p, irf_gold())
    assert (bad, s.correct) == ({1}, 22)
    glued = first.quote.replace("977.400,00 100,00", "977.400,00100,00")  # the PDF's own fault
    assert glued != first.quote
    p.holdings[0] = first.model_copy(update={"quote": glued})
    assert score_prediction(p, irf_gold())[1] == set()


def test_a_standard_title_without_rows_is_not_a_report_that_was_read(monkeypatch):
    real = fe.parse_report

    def empty(*args):
        result = real(*args)
        result.holdings = []
        return result

    monkeypatch.setattr(fe, "parse_report", empty)
    assert irf_baseline().status == "unsupported"


def test_a_failed_answer_keeps_its_model_and_text():
    class Says:
        model = "qwen"

        def __init__(self, reply):
            self.reply = reply

        def complete_json(self, *_):
            return self.reply

    [row] = fe.read_corpus(ROOT / "data/corpus.csv", ["IRF"])
    p = fe.run_llm(row, ROOT, Says("sorry"))
    assert (p.status, p.model, p.raw_output) == ("failed", "qwen", "sorry")
    assert fe.run_llm(row, ROOT, Says(None)).status == "failed"


def test_one_attempt_per_commit(monkeypatch, tmp_path, capsys):
    """And an attempt that stops half-way leaves a file behind."""
    monkeypatch.setattr(fe, "ROOT", tmp_path)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(fe, "_git", lambda root, *args: "" if args[0] == "status" else "c" * 40)
    monkeypatch.setattr(fe, "check_ready", lambda *args: None)
    calls = []

    def interrupted(*args, **kwargs):
        calls.append(1)
        raise KeyboardInterrupt

    monkeypatch.setattr(fe, "evaluate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        fe.main(["development"])
    [left] = (tmp_path / "data/evaluation").iterdir()
    assert json.loads(left.read_text())["state"] == "started"
    assert fe.main(["development"]) == 1 and len(calls) == 1
    assert "one attempt per commit" in capsys.readouterr().out


def test_a_path_is_not_a_way_around_the_fund_codes(monkeypatch):
    for argument in ("./GPB", "gpb/../GPB"):
        monkeypatch.setattr("sys.argv", ["evaluate_extraction", "recorded", argument])
        with pytest.raises(SystemExit):
            evaluate_extraction.main()


def test_a_date_does_not_show_a_value_of_zero():
    h = irf_baseline().holdings[0].model_copy(update={"value": Decimal(0), "quote": "10/08/26"})
    assert not fe._shows_value(h)
    assert fe._shows_value(h.model_copy(update={"quote": "OPSİYON 250,00 0,00 0,00"}))


def test_an_answer_with_only_unreadable_rows_costs_precision_too(monkeypatch):
    class Report:
        holdings, summary, model, raw_output = [], None, "qwen", "{}"
        errors = ["row 1 ('x') not converted: bad", "row 2 ('y') not converted: bad"]

    monkeypatch.setattr(fe, "extract_with_llm", lambda *args: Report())
    [row] = fe.read_corpus(ROOT / "data/corpus.csv", ["IRF"])
    p = fe.run_llm(row, ROOT, Report())
    assert (p.status, p.dropped) == ("failed", 2)
    assert score_prediction(p, irf_gold())[0].predicted_rows == 2


@pytest.mark.parametrize("name", ["Yusuf Eren", "Yusuf Eren ", "yusuf  eren", "Yusuf"])
def test_the_labeller_under_any_spelling_is_not_the_second_person(ready, name):
    gold = ready / "data/gold/IRF_2026-09.csv"
    text = gold.read_text(encoding="utf-8")
    signed = text.replace(
        "portfolio,-", 'portfolio,"etiketlendi (2026-12-20, Yusuf Eren): elle"', 1
    )
    gold.write_text(signed, encoding="utf-8")
    with pytest.raises(SystemExit, match="second person"):
        spot_check(["IRF", "--ok", "--by", name], ready)
    # Nor by writing the line by hand, or for other rows.
    digest, rows = rows_to_check(gold)
    numbers = " ".join(r["row_no"] for r in rows)
    header = "fund_code,gold_sha256,rows,checked_by,checked_on\n"
    for line in (f"IRF,{digest},{numbers},{name},x", f"IRF,{digest},1 2 3 4 5,Ahmet,x"):
        (ready / "data/gold/kontrol.csv").write_text(header + line + "\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="no second person"):
            check_ready("held-out", ready, dirty="")
    assert spot_check(["IRF", "--ok", "--by", "Ahmet"], ready) == 0
    check_ready("held-out", ready, dirty="")


def test_held_out_has_one_attempt_whatever_the_model(monkeypatch, tmp_path):
    monkeypatch.setattr(fe, "ROOT", tmp_path)
    (tmp_path / "data/evaluation").mkdir(parents=True)
    (tmp_path / "data/evaluation" / f"held-out_{'c' * 10}.json").write_text("{}")
    monkeypatch.setattr(fe, "_git", lambda root, *args: "" if args[0] == "status" else "c" * 40)
    monkeypatch.setattr(fe, "check_ready", lambda *args: None)
    monkeypatch.setattr(fe, "evaluate", lambda *a, **k: pytest.fail("scored twice"))
    for mode in ("recorded", "live"):
        assert fe.main(["held-out", "--llm", mode]) == 1


def test_the_f1_target_is_not_rounded(monkeypatch):
    """484 of 509 rows with 510 given is 0.94995: shown as 0.950, but below the target."""
    s = fe.Score(509, 510, 484, 484)
    assert round(s.f1, 4) == 0.95 and s.f1 < fe.MIN_F1
    monkeypatch.setitem(fe.SETS, "development", ("IRF",))
    monkeypatch.setattr(fe, "pooled", lambda scores: s)
    assert evaluate("development")["total"]["pipeline"]["f1_target"] == "missed"
