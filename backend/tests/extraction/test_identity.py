"""Is a row the instrument the report prints? (#55). Real reports, and the two real cases."""

import json
from decimal import Decimal

import pytest

from extraction.baseline import parse_report
from extraction.identity import heading_types, printed_rows
from extraction.isin import find_in_lines
from extraction.pdf_text import extract_pages
from extraction.validation import sign_printed, validate_report
from schemas.holding import AssetType, Status
from scripts.ingest_corpus import RECORDED, ROOT, _meta, read_corpus
from scripts.llm_manual import replay

IDENTITY = {
    "isin_missing", "isin_not_in_row", "type_mismatch", "currency_not_in_row",
    "currency_mismatch", "sign_mismatch", "fund_code_unknown",
}  # fmt: skip


def baseline(code: str):
    [row] = read_corpus(ROOT / "data" / "corpus.csv", [code])
    pages = extract_pages(ROOT / row["local_path"])
    return pages, parse_report(pages, _meta(row))


def recording(code: str) -> dict:
    [path] = RECORDED.glob(f"{code}_*.json")
    return json.loads(path.read_text(encoding="utf-8"))


# Standard template with wrapped names, split ISINs, short positions, foreign ETFs, precious metal.
@pytest.mark.parametrize("code", ["IRF", "PBI", "IRB", "TPC", "ECA", "IDY", "FGS", "TYH"])
def test_no_false_alarm_on_standard_reports(code):
    pages, result = baseline(code)
    issues = validate_report(result.holdings, result.summary, pages).issues
    assert [i for i in issues if i.code in IDENTITY] == []
    assert len(printed_rows(result.holdings, pages)) == len(result.holdings)  # every row was found


@pytest.mark.parametrize("path", sorted(RECORDED.glob("*.json")), ids=lambda p: p.name[:3])
def test_no_false_alarm_on_recorded_reports(path):
    _, check = replay(json.loads(path.read_text(encoding="utf-8")))
    assert [i for i in check.issues if i.code in IDENTITY] == []


@pytest.mark.parametrize("code", ["SUA", "USY"])
def test_gmstr_printed_under_equities_opens_into_fgs(code):
    record = recording(code)
    extraction, check = replay(record)
    [row] = [h for h in extraction.holdings if h.instrument_code == "GMSTR"]
    assert (row.asset_type, row.held_fund_code) == (AssetType.ETF, "FGS")
    assert not [i for i in check.issues if i.row_no == row.row_no]
    assert '"GMSTR"' in extraction.raw_output  # what the model said is kept

    # The same row as it was before #55 is flagged now.
    old = row.model_copy(update={"asset_type": AssetType.EQUITY, "held_fund_code": None})
    rows = [old if h.row_no == row.row_no else h for h in extraction.holdings]
    issues = validate_report(rows, extraction.summary, record["pages"]).issues
    assert [i.code for i in issues if i.row_no == row.row_no] == ["type_mismatch"]


def test_pbi_isins_split_in_the_middle_of_the_lines():
    """Seven of PBI's funds had no ISIN: the first half stands before the numbers."""
    _, result = baseline("PBI")
    by_code = {h.held_fund_code: h.isin for h in result.holdings if h.held_fund_code}
    assert by_code["AK3"] == "TRMAK3WWWWW3"
    assert by_code["TTE"] == "TRMTTEWWWWW0"
    assert all(by_code.values())


def test_swapped_isins_are_seen_although_both_are_on_the_page():
    pages, result = baseline("IRF")
    rows = list(result.holdings)
    a, b = rows[5], rows[6]
    assert a.isin and b.isin and a.page == b.page
    rows[5], rows[6] = (
        a.model_copy(update={"isin": b.isin}),
        b.model_copy(update={"isin": a.isin}),
    )
    check = validate_report(rows, result.summary, pages)
    flagged = {i.row_no for i in check.issues if i.code == "isin_not_in_row"}
    assert flagged == {a.row_no, b.row_no}
    assert check.holdings[5].status is Status.NEEDS_REVIEW


def test_a_held_code_must_exist_on_kap():
    pages, result = baseline("IRF")
    held = {h.held_fund_code for h in result.holdings if h.held_fund_code}
    check = validate_report(result.holdings, result.summary, pages, known_funds=held)
    assert check.issues == []
    check = validate_report(result.holdings, result.summary, pages, known_funds=held - {"BGP"})
    assert [i.code for i in check.issues] == ["fund_code_unknown"]


def test_ocr_text_is_not_judged_by_its_headings():
    """NJR's OCR keeps one heading of six; its funds and repos would all look like bonds."""
    record = recording("NJR")
    extraction, check = replay(record)
    assert "type_mismatch" not in {i.code for i in check.issues}
    issues = validate_report(extraction.holdings, extraction.summary, record["pages"]).issues
    assert "type_mismatch" in {i.code for i in issues}


@pytest.mark.parametrize(
    ("line", "types"),
    [
        ("A) HİSSE SENETLERİ", {AssetType.EQUITY, AssetType.ETF}),
        ("B.1.ÖZEL SEKTÖR BORÇLANMA ARAÇLARI", {AssetType.BOND}),
        ("R) VİOP NAKİT TEMİNAT İŞLEMLERİ", {AssetType.CASH}),
        ("C - TERS REPO İhraçcı Nominal Rayiç Değer Oran (%)", {AssetType.REPO}),
        ("Ç.2.SWAP", {AssetType.DERIVATIVE}),
        ("N) KATILMA BELGELERİ", {AssetType.FUND, AssetType.ETF}),
        ("AÇIĞA SATIŞ", None),
    ],
)
def test_headings_of_each_template(line, types):
    assert heading_types(line) == (True, None if types is None else frozenset(types))


@pytest.mark.parametrize(
    "line", ["YATIRIM FONU", "HİSSE SENEDİ FONU", "PAY SENEDİ YOĞUN FON", "REPO KARŞILIĞI 1,00"]
)
def test_a_wrapped_name_is_not_a_heading(line):
    assert heading_types(line) == (False, None)


def test_split_isin_needs_the_check_digit_and_two_lines():
    lines = ["AK3 - AK PORTFÖY TL AK TRMAK3WWWW 24.224,00", "PORTFÖY W3"]
    assert find_in_lines(lines) == {"TRMAK3WWWWW3"}
    assert find_in_lines([lines[0], "PORTFÖY W4"]) == set()
    assert find_in_lines([" ".join(lines)]) == set()


def test_sign_is_read_from_the_quote():
    line = "AEFES TL ANADOLU -64.900,00 17,74 02/10/26 18,04 -1.170.796,00 -0,26 -0,21 -0,21"
    assert sign_printed(Decimal("-1170796.00"), [line])
    assert not sign_printed(Decimal("1170796.00"), [line])
    apart = line.replace("-1.170.796,00", "- 1.170.796,00")  # can't be told from a dash
    assert sign_printed(Decimal("-1170796.00"), [apart])
    assert sign_printed(Decimal("1170796.00"), [apart])


# --- Astra's review of the first version (16 Dec): each of these passed as ok ---------------------


def validate(rows, result, pages) -> list:
    return validate_report(rows, result.summary, pages).issues


def replaced(rows, row_no: int, **update):
    return [h.model_copy(update=update) if h.row_no == row_no else h for h in rows]


def test_a_row_cannot_borrow_the_isin_of_a_missing_row_below_it():
    """AP7: without row 3 (weight 0.00), its ISIN used to count as part of row 2."""
    pages, result = baseline("AP7")
    rows = {h.row_no: h for h in result.holdings}
    assert rows[3].weight == 0 and rows[3].isin != rows[2].isin
    left = [h for h in replaced(result.holdings, 2, isin=rows[3].isin) if h.row_no != 3]
    assert [i.code for i in validate(left, result, pages) if i.row_no == 2] == ["isin_not_in_row"]


@pytest.mark.parametrize(
    "lines", [["HALKBANK", "2026 VADELİ"], ["TURKCELL", "2028"], ["TRANSFER", "FONU 2026"]]
)
def test_two_words_are_not_an_isin(lines):
    assert find_in_lines(lines) == set()


def test_an_ambiguous_split_isin_is_not_chosen():
    lines = ["AK TRMAK3WWWW 1,00", "24", "W3"]
    assert find_in_lines(lines) == {"TRMAK3WWWW24", "TRMAK3WWWWW3"}
    pages, result = baseline("PBI")
    pages = [p.replace("PORTFÖY W3", "PORTFÖY 24 W3", 1) for p in pages]
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["PBI"])
    again = parse_report(pages, _meta(row))
    [ak3] = [h for h in again.holdings if h.held_fund_code == "AK3"]
    assert ak3.isin is None
    codes = [i.code for i in validate(again.holdings, again, pages) if i.row_no == ak3.row_no]
    assert codes == ["isin_missing"]


def test_a_space_in_the_quote_does_not_hide_a_turned_sign():
    pages, result = baseline("IRB")
    row = result.holdings[5]
    assert row.value == Decimal("-22260.00") and row.weight == 0
    quote = row.quote.replace("-22.260,00", "- 22.260,00")
    rows = replaced(result.holdings, row.row_no, value=-row.value, quote=quote)
    assert [i.code for i in validate(rows, result, pages)] == ["sign_mismatch"]


def test_foreign_etfs_printed_under_equities_are_etfs():
    """ECA prints 'DISK US ETF' under foreign shares; GDX says ETF on the line below."""
    _, result = baseline("ECA")
    etfs = {h.instrument_code for h in result.holdings if h.asset_type is AssetType.ETF}
    assert etfs == {"DISK", "DRAM", "GDX"}


def test_the_ticker_is_read_from_the_line_not_from_the_model():
    record = recording("USY")
    reply = json.loads(record["reply"]) if isinstance(record["reply"], str) else record["reply"]
    reply["rows"][0] |= {"instrument_code": None, "name": "GÜMÜŞ"}
    record["reply"] = json.dumps(reply) if isinstance(record["reply"], str) else reply
    extraction, _ = replay(record)
    first = extraction.holdings[0]
    assert (first.asset_type, first.held_fund_code) == (AssetType.ETF, "FGS")


def test_currency_comes_from_the_row_before_the_isin():
    pages, result = baseline("IRF")
    row = result.holdings[0]
    assert row.isin.startswith("TR")
    rows = replaced(result.holdings, row.row_no, currency="TRX")
    assert [i.code for i in validate(rows, result, pages)] == ["currency_not_in_row"]


def test_a_currency_we_never_saw_is_not_an_alarm():
    """IDY's CAD cash row as AUD: the code is printed, only our table doesn't know it."""
    pages, result = baseline("IDY")
    pages = [p.replace("CAD", "AUD") for p in pages]
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IDY"])
    again = parse_report(pages, _meta(row))
    assert "AUD" in {h.currency for h in again.holdings}
    assert [i for i in validate(again.holdings, again, pages) if i.code in IDENTITY] == []


def test_an_etf_heading_allows_only_etfs():
    pages, result = baseline("IDY")
    etf = next(h for h in result.holdings if h.asset_type is AssetType.ETF)
    rows = replaced(result.holdings, etf.row_no, asset_type=AssetType.FUND)
    assert "type_mismatch" in {i.code for i in validate(rows, result, pages)}


@pytest.mark.parametrize("printed", ["TRENETG00028", "TRENETG00O27"])
def test_a_misprinted_isin_is_reported_not_dropped(printed):
    pages = [p.replace("TRENETG00027", printed) for p in baseline("IRF")[0]]
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IRF"])
    result = parse_report(pages, _meta(row))
    assert result.holdings[0].isin is None
    [issue] = validate(result.holdings, result, pages)
    assert (issue.code, issue.row_no) == ("isin_missing", 1) and printed in issue.message


def test_a_lower_case_isin_keeps_its_row():
    pages = [p.replace("TRENETG00027", "trenetg00027") for p in baseline("IRF")[0]]
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IRF"])
    result = parse_report(pages, _meta(row))
    assert len(result.holdings) == 23 and result.holdings[0].isin == "TRENETG00027"
