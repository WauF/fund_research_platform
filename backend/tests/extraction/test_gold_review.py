"""The gold review page and --apply: a row only loses TASLAK when a person marked it correct as it
is now. data/gold/ is not committed, so the gold file here is built from the IRF baseline."""

import csv
import json
from datetime import date
from pathlib import Path

import pytest

from extraction.baseline import parse_report
from scripts.gold_review import ROOT, apply, fingerprint, main, read_rows, render, tr_number
from scripts.gold_review import tr_percent as pct
from tests.extraction.test_baseline import IRF_META, IRF_PAGES

FIELDS = [
    "row_no", "page", "quote", "name", "asset_type", "isin", "instrument_code", "held_fund_code",
    "currency", "value", "weight", "weight_basis", "notes",
]  # fmt: skip
IRF_PDF = ROOT / "data/raw/IRF/IRF_2026-09.pdf"
TODAY = date(2026, 11, 29)


def write_gold(path: Path, newline: str = "\r\n") -> Path:
    holdings = parse_report(IRF_PAGES, IRF_META).holdings
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator=newline)
        writer.writeheader()
        for h in holdings:
            row = h.model_dump(mode="json")
            row = {k: "" if row.get(k) is None else str(row[k]) for k in FIELDS if k != "notes"}
            writer.writerow({**row, "notes": "TASLAK"})
    return path


@pytest.fixture
def gold(tmp_path):
    return write_gold(tmp_path / "IRF_2026-09.csv")


def verdicts(path: Path, marks: dict[str, bool]) -> dict:
    _, rows, _ = read_rows(path)
    by_no = {r["row_no"]: r for r in rows}
    return {
        "fund": "IRF",
        "rows": {
            n: {"ok": ok, "note": "" if ok else "yanlış değer", "fp": fingerprint(by_no[n])}
            for n, ok in marks.items()
        },
    }


def test_numbers_are_shown_as_the_report_prints_them():
    assert tr_number("977400.00") == "977.400,00"
    assert tr_number("-1170796.00") == "-1.170.796,00"
    assert tr_number("0.00") == "0,00"
    assert pct("0.0029") == "%0,29"


def test_every_row_gets_a_strip_of_its_pdf_page(gold):
    page, missing = render("IRF", gold, IRF_PDF)
    assert missing == []
    assert page.count('<section class="card"') == 23
    assert page.count('yarı" src="data:image/png;base64,') == 46  # left and right half per row
    assert page.count('<figure><img alt="Sayfa') == 2  # IRF's rows are on pages 1 and 2
    assert "977.400,00" in page and "%0,29" in page  # NETGL, in the report's format
    assert "<th>Ad</th><td>TEB A.Ş.</td>" in page  # rows without an ISIN also show the name


def test_apply_removes_taslak_only_from_rows_marked_correct(gold):
    before = gold.read_bytes()
    changed, report = apply(gold, verdicts(gold, {"1": True, "2": False}), "Akif", TODAY)
    assert changed == 1
    assert report == ["row 2 wrong: yanlış değer"]
    _, rows, newline = read_rows(gold)
    assert rows[0]["notes"] == "doğrulandı (2026-11-29, Akif): PDF ile"
    assert [r["notes"] for r in rows[1:]] == ["TASLAK"] * 22  # wrong and unreviewed rows stay
    assert newline == "\r\n"
    old, new = before.decode().splitlines(), gold.read_bytes().decode().splitlines()
    assert [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b] == [1]


def test_a_row_edited_after_review_needs_another_look(gold):
    marks = verdicts(gold, {"1": True, "3": True})
    text = gold.read_text(encoding="utf-8").replace("11927534.70", "11927534.07")  # row 3 edited
    gold.write_text(text, encoding="utf-8", newline="")
    changed, report = apply(gold, marks, "Akif", TODAY)
    assert changed == 1  # row 1 is still the row that was reviewed
    assert report == ["row 3: edited since it was reviewed, review it again"]
    assert read_rows(gold)[1][2]["notes"] == "TASLAK"


def test_notes_after_taslak_are_kept(gold):
    text = gold.read_text(encoding="utf-8")
    gold.write_text(text.replace("TASLAK", "TASLAK; KONTROL: ad", 1), encoding="utf-8", newline="")
    apply(gold, verdicts(gold, {"1": True}), "Akif", TODAY)
    assert read_rows(gold)[1][0]["notes"] == "doğrulandı (2026-11-29, Akif): PDF ile; KONTROL: ad"


def test_verdicts_for_another_fund_are_refused(tmp_path, monkeypatch):
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    write_gold(gold_dir / "IRF_2026-09.csv")
    monkeypatch.setattr("scripts.gold_review.GOLD", gold_dir)
    saved = tmp_path / "TPC_review.json"
    saved.write_text(json.dumps({"fund": "TPC", "rows": {}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="is for TPC, not IRF"):
        main(["IRF", "--apply", str(saved), "--by", "Akif"])
