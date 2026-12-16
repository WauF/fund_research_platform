"""Is a row the instrument the report prints? (#55). Real reports, and the two real cases."""

import json
from decimal import Decimal

import pytest

from extraction.baseline import parse_report
from extraction.identity import (
    PrintedRow,
    amounts_in,
    heading_types,
    known_ticker,
    printed_rows,
    unused_rows,
)
from extraction.isin import find_in_lines
from extraction.pdf_text import extract_pages
from extraction.validation import check_total_weights, sign_printed, validate_report
from schemas.holding import AssetType, Status, WeightBasis
from scripts.ingest_corpus import RECORDED, ROOT, _meta, read_corpus
from scripts.llm_manual import replay

IDENTITY = {
    "isin_missing", "isin_not_in_row", "type_mismatch", "currency_not_in_row",
    "currency_mismatch", "sign_mismatch", "fund_code_unknown", "isin_ambiguous", "duplicate_row",
    "fund_code_not_in_row", "fund_code_foreign",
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
    record = json.loads(path.read_text(encoding="utf-8"))
    extraction, check = replay(record)
    assert [i for i in check.issues if i.code in IDENTITY] == []
    assert len(printed_rows(extraction.holdings, record["pages"])) == len(extraction.holdings)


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
    assert [i.code for i in validate(rows, result, pages)] == ["currency_mismatch"]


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


# --- Astra's second round -------------------------------------------------------------------------


def reparsed(code: str, *changes: tuple[str, str]):
    """The baseline on a report whose text is changed as given. Every change must hit something."""
    [row] = read_corpus(ROOT / "data" / "corpus.csv", [code])
    pages = extract_pages(ROOT / row["local_path"])
    for old, new in changes:
        assert any(old in p for p in pages), old
        pages = [p.replace(old, new) for p in pages]
    return pages, parse_report(pages, _meta(row))


def test_a_quote_that_wraps_before_its_amounts_keeps_its_isin():
    pages, result = baseline("IDY")
    row = result.holdings[1]
    assert row.isin == "US6153691059"
    pages = [p.replace(row.isin, f"\n{row.isin}", 1) for p in pages]
    assert [i for i in validate(result.holdings, result, pages) if i.code in IDENTITY] == []
    lost = replaced(result.holdings, row.row_no, isin=None)
    assert "isin_missing" in {i.code for i in validate(lost, result, pages)}


def test_a_foreign_etf_is_never_a_kap_fund():
    _, result = reparsed("ECA", ("DISK US ETF", "DISK - US ETF"))
    [disk] = [h for h in result.holdings if h.name.startswith("DISK")]
    assert (disk.asset_type, disk.held_fund_code) == (AssetType.ETF, None)


def test_a_ticker_of_the_next_row_is_not_this_rows():
    assert known_ticker(["GMSTR QNB FİNANS 1,00 2,00"]) == "GMSTR"
    assert known_ticker(["AEFES ANADOLU EFES 5.834.400,00 0,37% GMSTR"]) is None
    assert known_ticker([]) is None


def test_the_wrong_half_of_an_ambiguous_isin_is_flagged_too():
    pages, result = reparsed("PBI", ("PORTFÖY W3", "PORTFÖY 24 W3"))
    [ak3] = [h for h in result.holdings if h.held_fund_code == "AK3"]
    for isin in ("TRMAK3WWWW24", "TRMAK3WWWWW3"):
        rows = replaced(result.holdings, ak3.row_no, isin=isin)
        codes = [i.code for i in validate(rows, result, pages) if i.row_no == ak3.row_no]
        assert codes == ["isin_ambiguous"]


def test_a_fund_code_is_not_a_currency():
    pages, result = baseline("PBI")
    [mad] = [h for h in result.holdings if h.held_fund_code == "MAD"]
    rows = replaced(result.holdings, mad.row_no, currency="MAD")
    assert [i.code for i in validate(rows, result, pages)] == ["currency_mismatch"]


def test_an_unknown_currency_read_as_lira_is_flagged():
    pages, result = reparsed("IDY", ("CAD", "AUD"))
    [aud] = [h for h in result.holdings if h.currency == "AUD"]
    rows = replaced(result.holdings, aud.row_no, currency="TRY")
    assert "currency_mismatch" in {i.code for i in validate(rows, result, pages)}


@pytest.mark.parametrize("split", ["TRENETG\n00027", "TRENETG0\n0027"])
def test_a_share_isin_split_early_is_still_read(split):
    pages, result = reparsed("IRF", ("TRENETG00027", split))
    assert result.holdings[0].isin == "TRENETG00027"
    assert validate(result.holdings, result, pages) == []


@pytest.mark.parametrize(
    "lines", [["DENIZBANK", "109 GÜN"], ["SECURITIES", "18"], ["CATERPILLAR", "0"]]
)
def test_words_that_start_like_a_country_are_not_an_isin(lines):
    assert find_in_lines(lines) == set()


@pytest.mark.parametrize(
    ("line", "amounts"),
    [
        ("HAZİNE 01.03.2028 30/09/26 TRT010328T12", 0),  # dates
        ("3.503.792,4658 0,047745793", 2),  # EID: four and nine decimals
        ("-64.900,00 17,746365 -1.170.796,00", 3),
        ("5000,00 5210,68 %0,00", 3),  # no thousands separator
        ("102.00 414.0014.07.2026", 1),  # GTM glues a price to a date
    ],
)
def test_amounts_are_told_from_dates(line, amounts):
    assert amounts_in(line) == amounts


def test_more_than_one_space_before_the_amount():
    for apart in ("-  22.260,00", "-\t22.260,00"):
        assert sign_printed(Decimal("-22260.00"), [f"AEFES TL {apart} 0,00"])


def test_the_stored_weight_cannot_turn_its_sign():
    """The printed total weight is a column of its own, read after the other checks."""
    _, result = baseline("IRB")
    small = next(h for h in result.holdings if -0.0005 < h.weight < 0 and h.value < 0)
    stored = [
        h.model_copy(update={"weight_basis": WeightBasis.TOTAL, "weight": -h.weight})
        if h is small
        else h
        for h in result.holdings
    ]
    issues = check_total_weights(stored, result.summary, result.holdings)
    assert [i.row_no for i in issues] == [small.row_no]


# --- Astra's third round --------------------------------------------------------------------------


def test_a_quote_that_runs_into_the_next_row_does_not_lend_its_fund_code():
    """USY: UP2 (51% of the fund) with the next row's code, UPD, at the end of its quote."""
    record = recording("USY")
    extraction, _ = replay(record)
    rows = extraction.holdings
    at = next(i for i, h in enumerate(rows) if h.held_fund_code == "UP2")
    assert rows[at + 1].held_fund_code == "UPD" and rows[at].weight > Decimal("0.5")
    page = record["pages"][rows[at].page - 1]
    start = page.index(rows[at].quote)
    until = page.index("UPD", start + len(rows[at].quote)) + 3
    wrong = replaced(rows, rows[at].row_no, quote=page[start:until], held_fund_code="UPD")
    codes = [i.code for i in validate(wrong, extraction, record["pages"]) if i.row_no]
    assert codes == ["fund_code_not_in_row"]


def test_a_foreign_etf_with_the_ticker_of_a_kap_fund():
    """SHE holds the American ETF SHE: as a fund code that would be the fund holding itself."""
    pages, result = baseline("SHE")
    [etf] = [h for h in result.holdings if h.isin == "US78468R7474"]
    assert etf.held_fund_code is None
    rows = replaced(result.holdings, etf.row_no, held_fund_code="SHE")
    assert [i.code for i in validate(rows, result, pages)] == ["fund_code_foreign"]


def test_a_long_quote_cannot_borrow_the_next_rows_isin():
    pages, result = baseline("AP7")
    rows = {h.row_no: h for h in result.holdings}
    page = pages[rows[2].page - 1]
    start = page.index(rows[2].quote)
    until = page.index("AHGAZ", start) + len("AHGAZ")
    left = replaced(result.holdings, 2, quote=page[start:until], isin=rows[3].isin)
    left = [h for h in left if h.row_no != 3]
    assert "isin_not_in_row" in {i.code for i in validate(left, result, pages) if i.row_no == 2}


# --- rows the extraction left out -----------------------------------------------------------------

LOST = {"GTM": "MPARK.E", "NJR": "FB AYTEMİZ"}  # the only two in 38 reports, both known


@pytest.mark.parametrize("path", sorted(RECORDED.glob("*.json")), ids=lambda p: p.name[:3])
def test_only_the_two_known_lost_rows_are_reported(path):
    _, check = replay(json.loads(path.read_text(encoding="utf-8")))
    lost = [i.message for i in check.issues if i.code == "row_not_extracted"]
    expected = LOST.get(path.name[:3])
    assert len(lost) == bool(expected)
    assert all(m.startswith(f"printed, but not extracted: {expected}") for m in lost)


def test_one_of_two_equal_lots_missing_is_seen():
    row = PrintedRow(("AEFES 1.000,00 2.000,00",), None, None)
    table = ["AEFES 1.000,00 2.000,00"] * 2 + ["GRUP TOPLAMI 2.000,00 4.000,00"]
    assert unused_rows(table, [row]) == ["AEFES 1.000,00 2.000,00"]
    assert unused_rows(table, [row, row]) == []


def test_one_bad_quote_excuses_one_line_only():
    """Two USY options are worth 0: a bad quote of one used to hide that the other was missing."""
    record = recording("USY")
    extraction, _ = replay(record)
    zero = [h for h in extraction.holdings if h.value == 0]
    assert len(zero) >= 2
    rows = [h for h in extraction.holdings if h is not zero[1]]
    rows = replaced(rows, zero[0].row_no, quote="BAŞKA BİR SATIR 0,00 0,00%")
    codes = [i.code for i in validate(rows, extraction, record["pages"])]
    assert "quote_not_found" in codes and codes.count("row_not_extracted") == 1
