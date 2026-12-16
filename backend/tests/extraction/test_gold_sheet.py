"""The blank label sheet and its conversion (#64). The verified gold files are typed into blank
sheets the way a labeller would and must come back unchanged, quotes included."""

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from extraction.baseline import parse_report
from extraction.evaluate import read_gold, score
from scripts import gold_sheet
from scripts.gold_review import scored_fields, tr_number
from scripts.gold_sheet import COLUMNS, GOLD_FIELDS, INFO, ROOT, SUMMARY, blank_sheet, read_sheet
from tests.extraction.test_baseline import IRF_META, IRF_PAGES

GOLD = ROOT / "data" / "gold"
COLUMN = {key: i for i, (key, *_) in enumerate(COLUMNS, 1)}
INFO_ROW = {key: i for i, (key, _) in enumerate(INFO, 1)}
SUMMARY_ROW = {key: i for i, (key, _) in enumerate(SUMMARY, 2)}


def rows_of(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def as_printed(text: str) -> str:
    places = max(2, len(text.partition(".")[2]))
    return tr_number(text, places)


def filled(fund: str, ratios: str = "İki oran: FPD ve FTD"):
    wb = blank_sheet(fund)
    info = wb["Bilgi"]
    for key, text in (("labeller", "Deneme"), ("date", "20.12.2026"),
                      ("numbers", "Türkçe: 1.234.567,89"), ("ratios", ratios)):  # fmt: skip
        info[f"B{INFO_ROW[key]}"] = text
    table = wb["Satırlar"]
    for r, row in enumerate(rows_of(GOLD / f"{fund}_2026-09.csv"), 2):
        for key, column in COLUMN.items():
            text = "" if key == "notes" else row[key]
            if key == "value":
                text = as_printed(text)
            if key == "weight":
                text = as_printed(str((Decimal(text) * 100).normalize().__format__("f")))
            table.cell(r, column).value = text or None
    summary = wb["Özet"]
    (amounts,) = rows_of(GOLD / f"{fund}_2026-09_summary.csv")
    summary["B1"] = amounts["page"]
    for key, r in SUMMARY_ROW.items():
        summary[f"B{r}"] = as_printed(amounts[key])
    return wb


def read(wb, tmp_path: Path, fund: str = "IRF"):
    path = tmp_path / f"{fund}.xlsx"
    wb.save(path)
    return read_sheet(path, gold_sheet.pdf_path(fund))


@pytest.mark.parametrize("fund", ["IRF", "ICH", "IRB", "TPC"])
def test_a_verified_gold_file_survives_the_sheet(fund, tmp_path):
    labels = read(filled(fund), tmp_path, fund)
    assert labels.errors == []
    expected = rows_of(GOLD / f"{fund}_2026-09.csv")
    assert len(labels.rows) == len(expected) > 20
    numbers = ("value", "weight")
    for ours, gold in zip(labels.rows, expected, strict=True):
        for key in GOLD_FIELDS[:-1]:  # the notes say who labelled it
            if key in numbers:
                assert Decimal(ours[key]) == Decimal(gold[key]), (gold["row_no"], key)
            else:
                assert ours[key] == gold[key], (gold["row_no"], key)
    assert labels.rows[0]["notes"] == "etiketlendi (2026-12-20, Deneme): PDF'ten elle"
    (summary,) = rows_of(GOLD / f"{fund}_2026-09_summary.csv")
    for key in SUMMARY_ROW:
        assert Decimal(labels.summary[key]) == Decimal(summary[key])


def test_the_converted_file_scores_like_the_gold_file(tmp_path):
    labels = read(filled("IRF"), tmp_path)
    path, _ = gold_sheet.write_gold(labels, tmp_path)
    s = score(parse_report(IRF_PAGES, IRF_META).holdings, read_gold(path))
    assert (s.f1, s.gold_verified, s.max_weight_error_pp) == (1.0, True, 0)
    assert len(s.weight_errors_pp) == 23


def test_the_blank_sheet_is_blank_and_refuses_to_convert(tmp_path):
    for fund in gold_sheet.HELD_OUT:
        wb = blank_sheet(fund)
        cells = [c.value for line in wb["Satırlar"].iter_rows(min_row=2) for c in line]
        assert cells and not any(cells)
        assert not any(wb["Özet"][f"B{r}"].value for r in range(1, 8))
    labels = read(blank_sheet("IRF"), tmp_path)
    assert len(labels.errors) == 4 and labels.rows == []  # name, date, number format, ratios


def test_a_single_ratio_is_kept_as_unknown_and_without_a_warning(tmp_path):
    labels = read(filled("IRF", "Tek oran"), tmp_path)
    assert {r["weight_basis"] for r in labels.rows} == {"unknown"}
    assert not [w for w in labels.warnings if "oran" in w]


@pytest.mark.parametrize(
    ("column", "typed", "message"),
    [
        ("value", "977,400.00", "sayı biçimine uymuyor"),  # English number, Turkish report
        ("value", 977400.5, "Excel bunu sayıya"),
        ("value", None, "değer boş"),
        ("weight", None, "oran boş"),
        ("isin", "TRENETG0002", "ISIN biçiminde değil"),
        ("asset_type", "hisse", "listede yok"),
        ("held_fund_code", "FGS", "yalnız fund ve etf"),  # row 1 is an equity
        ("page", "99", "sayfa 1 ile"),
        ("name", None, "ad boş"),
    ],
)
def test_a_wrong_cell_is_an_error_with_its_row(column, typed, message, tmp_path):
    wb = filled("IRF")
    wb["Satırlar"].cell(2, COLUMN[column]).value = typed
    (error,) = read(wb, tmp_path).errors
    assert error.startswith("Satırlar 2") and message in error


@pytest.mark.parametrize(
    ("column", "typed", "message"),
    [
        ("isin", "TRENETG00028", "kontrol hanesi"),
        ("value", "977.500,00", "bulunamadı"),  # a typo: the PDF doesn't print it
        ("weight", "2,90", "oran değerle uyuşmuyor"),
    ],
)
def test_a_doubtful_cell_is_a_warning_and_is_kept_as_typed(column, typed, message, tmp_path):
    wb = filled("IRF")
    wb["Satırlar"].cell(2, COLUMN[column]).value = typed
    labels = read(wb, tmp_path)
    assert labels.errors == [] and len(labels.rows) == 23
    assert [w for w in labels.warnings if w.startswith("Satırlar 2:") and message in w]


def test_a_missing_row_shows_in_the_total(tmp_path):
    wb = filled("IRF")
    assert not [w for w in read(wb, tmp_path).warnings if "toplamı FPD" in w]
    wb["Satırlar"].delete_rows(4)
    labels = read(wb, tmp_path)
    assert len(labels.rows) == 22
    assert [w for w in labels.warnings if "toplamı FPD" in w]


def test_a_row_without_a_printed_ratio_stays_empty_and_is_not_scored(tmp_path):
    wb = filled("IRF")
    wb["Satırlar"].cell(2, COLUMN["weight"]).value = None
    wb["Satırlar"].cell(2, COLUMN["notes"]).value = "oran basılı değil"
    labels = read(wb, tmp_path)
    assert labels.errors == [] and labels.rows[0]["weight"] == ""
    assert labels.rows[0]["notes"].endswith("; oran basılı değil")
    assert ("Oran (portfolio)", "— (basılı değil)") in scored_fields(labels.rows[0])
    path, _ = gold_sheet.write_gold(labels, tmp_path)
    s = score(parse_report(IRF_PAGES, IRF_META).holdings, read_gold(path))
    assert s.f1 == 1.0 and len(s.weight_errors_pp) == 22 and s.basis_mismatches == 0


def test_liabilities_become_negative_however_they_are_typed(tmp_path):
    wb = filled("IRF")
    cell = wb["Özet"][f"B{SUMMARY_ROW['liabilities']}"]
    assert cell.value.startswith("-")
    cell.value = cell.value.removeprefix("-")
    labels = read(wb, tmp_path)
    assert Decimal(labels.summary["liabilities"]) < 0
    assert not [w for w in labels.warnings if w.startswith("Özet")]


def test_another_pdf_than_the_sheets_is_refused(tmp_path):
    wb = filled("IRF")
    wb["Bilgi"][f"B{INFO_ROW['sha256']}"] = "0" * 64
    (error,) = read(wb, tmp_path).errors
    assert "sha256" in error


def test_commands_never_overwrite_a_sheet_or_a_gold_file(tmp_path):
    for part in ("data/gold", "data/raw/IRF"):
        (tmp_path / part).mkdir(parents=True)
    (tmp_path / "data/corpus.csv").write_bytes((ROOT / "data/corpus.csv").read_bytes())
    gold_sheet.pdf_path("IRF", tmp_path).write_bytes(gold_sheet.pdf_path("IRF").read_bytes())
    assert gold_sheet.main(["new", "IRF"], tmp_path) == 0
    with pytest.raises(SystemExit, match="already exists"):
        gold_sheet.main(["new", "IRF"], tmp_path)
    assert gold_sheet.main(["convert", "IRF"], tmp_path) == 1  # blank: errors, nothing written
    assert list((tmp_path / "data/gold").glob("*.csv")) == []
    filled("IRF").save(gold_sheet.sheet_path("IRF", tmp_path))
    assert load_workbook(gold_sheet.sheet_path("IRF", tmp_path))["Satırlar"]["B2"].value
    assert gold_sheet.main(["check", "IRF"], tmp_path) == 0
    assert list((tmp_path / "data/gold").glob("*.csv")) == []
    assert gold_sheet.main(["convert", "IRF"], tmp_path) == 0
    with pytest.raises(SystemExit, match="--force"):
        gold_sheet.main(["convert", "IRF"], tmp_path)


# --- Astra's review -------------------------------------------------------------------------------


def edited(column: str, typed, row: int = 2):
    wb = filled("IRF")
    wb["Satırlar"].cell(row, COLUMN[column]).value = typed
    return wb


@pytest.mark.parametrize(
    ("column", "typed", "message"),
    [
        ("isin", "=D3", "formül"),  # used to become an empty ISIN, without a word
        ("value", "=1+1", "formül"),
        ("instrument_code", 123, "Excel bunu sayıya"),  # 00123 may have been typed
        ("value", "(-977.400,00)", "sayı biçimine uymuyor"),  # negative twice was positive
    ],
)
def test_what_excel_or_a_typo_changed_is_refused(column, typed, message, tmp_path):
    (error,) = read(edited(column, typed), tmp_path).errors
    assert message in error


def test_a_row_the_labeller_marked_taslak_stays_taslak(tmp_path):
    labels = read(edited("notes", "TASLAK: ISIN'e yeniden bakılacak"), tmp_path)
    path, _ = gold_sheet.write_gold(labels, tmp_path)
    assert [g.row_no for g in read_gold(path) if g.draft] == [1]


def test_an_empty_ratio_needs_its_reason(tmp_path):
    wb = edited("weight", None)
    wb["Satırlar"].cell(2, COLUMN["notes"]).value = "ad iki satıra bölünmüş"
    (error,) = read(wb, tmp_path).errors
    assert "oran basılı değil" in error


@pytest.mark.parametrize(
    ("column", "typed", "message"),
    [
        ("weight", "0,00", "oran 0"),
        ("weight", "0,26", "FTD oranı"),  # the other ratio on NETGL's line
        ("isin", "TRAAEFES91A9", "TRENETG00027 basılı"),  # valid, but another share's
        ("isin", None, "TRENETG00027 basılı"),
        ("value", "0,00", "değer 0"),
    ],
)
def test_a_wrong_label_that_looks_fine_is_a_warning(column, typed, message, tmp_path):
    labels = read(edited(column, typed), tmp_path)
    assert labels.errors == []
    assert [w for w in labels.warnings if w.startswith("Satırlar 2:") and message in w]


@pytest.mark.parametrize("fund", ["IRF", "ICH", "IRB", "TPC"])
def test_the_checks_are_quiet_on_correct_labels(fund, tmp_path):
    """Except where the label or the report really is wrong: futures at 0, and TPC's ratio."""
    warnings = read(filled(fund), tmp_path, fund).warnings
    assert [w for w in warnings if "değer 0" not in w and "uyuşmuyor" not in w] == []


class OnePage(gold_sheet._Pages):
    def __init__(self, *lines: str) -> None:
        self.lines, self._used = [list(lines)], set()


def test_a_quote_has_the_same_number_with_the_same_sign():
    pages = OnePage("AAA -123,45", "AAA (123,45)", "AAA 123,456", "AAA 5.123,45")
    assert pages.quote(1, "123,45", ["AAA"]) == (
        "AAA 123,456",
        "sayı satırda başka bir sayıya yapışık",
    )
    assert pages.quote(1, "-123,45", ["AAA"]) == ("AAA -123,45", "")


def test_a_line_of_another_instrument_is_doubted():
    pages = OnePage("BBB 123,45", "AAA 123,45")
    assert pages.quote(1, "123,45", ["AAA"]) == ("AAA 123,45", "")
    line, doubt = pages.quote(1, "123,45", ["AAA"])
    assert line == "BBB 123,45" and "geçmiyor" in doubt


def test_two_swapped_isins_are_seen(tmp_path):
    """Both are on the page; neither belongs to the row it stands in."""
    wb = filled("IRF")
    table, column = wb["Satırlar"], COLUMN["isin"]
    first, other = table.cell(2, column), table.cell(5, column)
    first.value, other.value = other.value, first.value
    warnings = [w for w in read(wb, tmp_path).warnings if "ISIN" in w]
    assert [w.split(":")[0] for w in warnings] == ["Satırlar 2", "Satırlar 5"]


def test_a_note_about_something_else_does_not_excuse_an_empty_ratio(tmp_path):
    wb = edited("weight", None, row=3)
    wb["Satırlar"].cell(3, COLUMN["notes"]).value = "ISIN basılı değil"
    (error,) = read(wb, tmp_path).errors
    assert "oran basılı değil" in error


@pytest.mark.parametrize(("row", "ftd"), [(13, "0,04"), (22, "0,07")])
def test_the_ftd_ratio_is_seen_on_small_rows_too(row, ftd, tmp_path):
    warnings = read(edited("weight", ftd, row), tmp_path).warnings
    assert [w for w in warnings if w.startswith(f"Satırlar {row}:") and "FTD oranı" in w]
