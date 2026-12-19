"""Rule-based baseline on the real IRF report text (tests/extraction/data/, pdfplumber output).

Expected values come from data/irf_look_through_elle.csv, built by hand from the PDF.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from exposure.graph import build_graph
from extraction.baseline import (
    ReportMeta,
    UnsupportedTemplate,
    _n,
    _read_numbers,
    _Row,
    check_template,
    detect_meta,
    parse_report,
    to_total_basis,
)
from extraction.pdf_text import extract_pages
from extraction.validation import validate_report
from schemas.holding import AssetType, ReportKind, Status, WeightBasis
from scripts.ingest_corpus import ROOT, _meta, read_corpus

DATA = Path(__file__).parent / "data"
IRF_PAGES = json.loads((DATA / "irf_2026-09_pages.json").read_text(encoding="utf-8"))["pages"]
IRF_META = ReportMeta("IRF", date(2026, 9, 28), date(2026, 10, 2), ReportKind.WEEKLY)

# (KAP code, ISIN, value TL, weight of portfolio value) for IRF's 20 sub-funds.
IRF_FUNDS = [
    ("BGP", "TRYAKPO00625", "40073740.62", "0.1202"),
    ("DLY", "TRMDLYWWWWW9", "31610615.00", "0.0950"),
    ("ECA", "TRMECKWWWWW5", "2370258.82", "0.0071"),
    ("EIB", "TRYISVH00029", "4818269.52", "0.0145"),
    ("GPB", "TRYGAPO00029", "5977044.08", "0.0180"),
    ("GPZ", "TRYGAPO00615", "30688335.00", "0.0922"),
    ("GTF", "TRMBD1WWWWW5", "2545857.88", "0.0077"),
    ("ICH", "TRYA1PY00313", "4373450.36", "0.0131"),
    ("ICN", "TRYISTP00539", "157553.45", "0.0005"),
    ("IOO", "TRYISPO00969", "39578963.29", "0.1189"),
    ("IRB", "TRYISTP00836", "37112177.64", "0.1115"),
    ("NJR", "TRYNRPO00144", "4351779.74", "0.0131"),
    ("PGD", "TRYQPYS00300", "2152620.61", "0.0065"),
    ("PPI", "TRYYAPO00865", "30913961.00", "0.0929"),
    ("PTO", "TRYA1PY00537", "3724488.84", "0.0112"),
    ("SUA", "TRYDUUM00010", "10796492.03", "0.0324"),
    ("TE4", "TRYTEBP00187", "11508509.11", "0.0346"),
    ("TMV", "TRYTRPY00058", "261168.05", "0.0008"),
    ("TPF", "TRYTACP00019", "14822492.96", "0.0445"),
    ("ZBJ", "TRYZIPO00394", "32373504.00", "0.0973"),
]


@pytest.fixture(scope="module")
def irf():
    return parse_report(IRF_PAGES, IRF_META)


def test_irf_row_count_and_types(irf):
    types = [h.asset_type for h in irf.holdings]
    assert len(types) == 23
    assert types.count(AssetType.FUND) == 20
    assert types[:3] == [AssetType.EQUITY, AssetType.DEPOSIT, AssetType.CASH]
    assert irf.warnings == []


@pytest.mark.parametrize("code,isin,value,weight", IRF_FUNDS)
def test_irf_sub_fund_matches_reference(irf, code, isin, value, weight):
    (h,) = [h for h in irf.holdings if h.held_fund_code == code]
    assert (h.isin, h.value, h.weight) == (isin, Decimal(value), Decimal(weight))
    assert h.weight_basis is WeightBasis.PORTFOLIO


def test_irf_split_isin_joined(irf):
    # DLY's ISIN is printed as 'TRMDLYWWWW' and 'W9' on two lines.
    (dly,) = [h for h in irf.holdings if h.held_fund_code == "DLY"]
    assert dly.isin == "TRMDLYWWWWW9"


def test_irf_non_fund_rows(irf):
    netgl, teb, viop = irf.holdings[:3]
    assert (netgl.instrument_code, netgl.isin, netgl.value) == (
        "NETGL",
        "TRENETG00027",
        Decimal("977400.00"),
    )
    assert teb.value == Decimal("9754344.52")
    # VİOP collateral has no FTD column: the reading with value / FPD = 3.58% must win.
    assert (viop.value, viop.weight) == (Decimal("11927534.70"), Decimal("0.0358"))


def test_irf_summary(irf):
    s = irf.summary
    assert s.portfolio_value == Decimal("332870561.22")
    assert s.receivables == Decimal("56572172.96")
    assert s.liabilities == Decimal("-11047843.53")
    assert s.total_value == Decimal("378395976.36")
    assert s.page == 2


def test_irf_passes_validation(irf):
    result = validate_report(irf.holdings, irf.summary, IRF_PAGES)
    assert result.ok, result.issues
    assert all(h.status is Status.OK for h in result.holdings)


def test_one_run_id_per_parse(irf):
    ids = {h.extraction_run_id for h in irf.holdings} | {irf.summary.extraction_run_id}
    assert len(ids) == 1
    assert parse_report(IRF_PAGES, IRF_META).holdings[0].extraction_run_id not in ids


def test_quotes_and_pages_are_real(irf):
    for h in irf.holdings:
        assert h.quote in IRF_PAGES[h.page - 1]


def test_weekly_report_without_dates_needs_meta():
    # IRF's header says only "Eylül-2026" although the report is weekly.
    with pytest.raises(UnsupportedTemplate, match="weekly"):
        detect_meta(IRF_PAGES)


def test_detect_meta_from_date_range():
    page = IRF_PAGES[0].replace("Eylül-2026", "28/09/2026 - 02/10/2026", 1)
    meta = detect_meta([page, *IRF_PAGES[1:]])
    assert meta == IRF_META


def test_detect_meta_monthly():
    pages = [
        p.replace("HAFTA İÇİNDE", "AY İÇİNDE").replace("Haftalık Pay", "Aylık Pay")
        for p in IRF_PAGES
    ]
    meta = detect_meta(pages)
    assert (meta.period_start, meta.period_end, meta.report_kind) == (
        date(2026, 9, 1),
        date(2026, 9, 30),
        ReportKind.MONTHLY,
    )


@pytest.mark.parametrize(
    "pages,reason",
    [
        (["", ""], "scanned"),  # NJR, NLK: no text layer
        (
            ["YATIRIM FONLARI PORTFÖY DAĞILIM RAPORU\nRapor Dönemi 01/09/2026"],
            "standard",
        ),  # Garanti
    ],
)
def test_other_templates_rejected(pages, reason):
    with pytest.raises(UnsupportedTemplate, match=reason):
        parse_report(pages, IRF_META)


def test_report_start_page_found_when_pages_out_of_order():
    # TPF's PDF starts with section VIII; the title page comes later.
    first = check_template(["VIII-İTFALAR\n...", *IRF_PAGES])
    assert first[0].startswith("IRF-")


def test_short_position_and_fund_code_variants():
    rows = (
        "HİSSE SENETLERİ\n"
        "AEFES TL ANADOLU -64.900,00 17,746365 02/10/26 80100511 18,040000 -1.170.796,00"
        " -0,26 -0,21 -0,21\n"
        "TRAAEFES91A9\n"
        "DİĞER\n"
        "KVS TL AZİMUT 223.000,00 3,962745 30/09/26 3,973590 886.110,57 100,00 0,62 0,63\n"
        "(CKL) YAPI KREDİ TL YAPI 1.259.181,00 1,588334 03/09/26 1,601334 2.016.369,35"
        " 2,05 2,03 2,03\n"
        "Borsa Y.Fonu Türk\n"
        "GMSTR TL QNB 1.700.000,00 640,174238 10/08/26 80100103 572,000000 972.400.000,00"
        " 19,73 18,67 18,53\n"
    )
    page = IRF_PAGES[0].split("HİSSE SENETLERİ")[0] + rows + "IV-FON TOPLAM DEĞERİ TABLOSU\n"
    result = parse_report([page], IRF_META)
    short, kvs, ckl, gmstr = result.holdings
    assert (short.value, short.weight, short.isin) == (
        Decimal("-1170796.00"),
        Decimal("-0.0021"),
        "TRAAEFES91A9",
    )
    assert [kvs.held_fund_code, ckl.held_fund_code] == ["KVS", "CKL"]
    assert (gmstr.asset_type, gmstr.instrument_code, gmstr.held_fund_code) == (
        AssetType.ETF,
        "GMSTR",
        "FGS",
    )


# Real lines from the September corpus (ECA, DLY, PIS, AP7, IDY), with the continuation lines that
# matter. Rows without a currency token used to take the whole printed line as their name.
NAME_ROWS = (
    "HİSSE SENETLERİ\n"
    # ECA: pdfplumber writes AKBNK's name one letter per line; the ticker lands on the next line.
    "K TRAAKBNK91N6 205.000,01 69,420791 23/09/26 80100511 67,000000 13.735.000,54 4,94 4,44 4,58\n"
    "AKBNK TL A\nT\nK\n"
    "K TRAAKBNK91N6 5.000,00 69,364344 30/09/26 80100511 67,000000 335.000,00 0,12 0,11 0,11\n"
    "EUPWR TL EUROPOW 120.000,00 58,113701 30/09/26 80100517 50,100000 6.012.000,00"
    " 2,16 1,94 2,00\n"
    "TEKNOLOJİ TREEUPW00019\n"
    # A second EUPWR lot: no name at all, only its ISIN on a continuation line.
    "30.000,00 56,712502 30/09/26 80100517 50,100000 1.503.000,00 0,54 0,49 0,50\n"
    "TEKNOLOJİ TREEUPW00019\n"
    "TPP\n"
    "TPP 01/10/26 0 38,90 500.532.876,71 38,900000 30/09/26 275964 500.532.876,71 38,900000"
    " 500.532.876,71 62,50 0,86 0,86\n"
    "TPP 01/10/26 0 39,00 300.320.547,95 39,000000 30/09/26 275990 300.320.547,95 39,000000"
    " 300.320.547,95 37,50 0,52 0,52\n"
    "BPP 14/09/26 0 45,00 3.211.835,62 45,000000 11/09/26 146626 3.211.835,62 45,000000"
    " 3.211.835,62 0,65 0,25 0,25\n"
    "VIOP Nakit Teminatı\n"
    "VIOP Nakit Teminatı 65.404.388,00 65.404.388,00 100,00 35,87\n"
    # TPC: "USD" is part of the name here; the rest of the name is on the next line.
    "Yurtdışı Futures USD Nakit Teminatı\n"
    "Yurtdışı Futures USD 835.998,44 40.905.654,47 100,00 0,02\n"
    "Nakit Teminatı\n"
    "Döviz\n"
    "USD USD ABD 123.210,72 48,731190 30/09/26 48,930300 6.028.737,49 0,00 0,00 2,01\n"
    "CAD CAD CAD 142,20 27,375246 30/09/26 34,453200 4.899,25 0,00 0,00 0,00\n"
)


@pytest.fixture(scope="module")
def named():
    page = IRF_PAGES[0].split("HİSSE SENETLERİ")[0] + NAME_ROWS + "IV-FON TOPLAM DEĞERİ TABLOSU\n"
    return parse_report([page], IRF_META).holdings


def test_names_have_no_amounts_or_dates(named):
    assert [h.name for h in named] == [
        "AKBNK", "AKBNK", "EUPWR", "EUPWR", "TPP", "TPP", "BPP",
        "VIOP Nakit Teminatı", "Yurtdışı Futures USD Nakit Teminatı", "USD", "CAD",
    ]  # fmt: skip
    assert [h.isin for h in named[:4]] == ["TRAAKBNK91N6"] * 2 + ["TREEUPW00019"] * 2


def test_instrument_code_only_where_one_is_printed(named):
    # A bank or a currency is not an instrument code (gold rule 9); tickers and market codes are.
    assert [h.instrument_code for h in named] == [
        "AKBNK", "AKBNK", "EUPWR", "EUPWR", "TPP", "TPP", "BPP", None, None, None, None,
    ]  # fmt: skip


def test_currency_rows_keep_their_currency(named):
    # CAD is not in CURRENCIES; it used to become TRY and merge into the CASH:TRY node.
    assert [h.currency for h in named[-2:]] == ["USD", "CAD"]


def test_foreign_collateral_value_is_tl_and_nominal_is_not_read_as_value(named):
    # TPC row 6: 835.998,44 is the USD nominal, 40.905.654,47 the TL value (x 48,9303, the USD
    # rate the report prints); 0,02 is FPD (KAP computed it from the USD nominal: a printing error).
    usd_collateral = named[8]
    assert (usd_collateral.currency, usd_collateral.value, usd_collateral.weight) == (
        "USD",
        Decimal("40905654.47"),
        Decimal("0.0002"),
    )


def test_money_market_lots_are_one_graph_leaf(named):
    graph = build_graph(named)
    leaves = {key for _, key in graph.out_edges("FUND:IRF")}
    assert {"REPO:TPP", "REPO:BPP", "CASH:TRY", "CASH:USD", "CASH:CAD"} <= leaves  # #61
    assert graph["FUND:IRF"]["REPO:TPP"]["weight"] == pytest.approx(0.0138)  # 0,86 + 0,52
    named_keys = [k for k in leaves if k.startswith(("NAME:", "REPO:"))]
    assert not any(any(c.isdigit() for c in k) for k in named_keys)


# FTD weight (share of IRF's total value) of each sub-fund, as printed.
# Same as data/irf_look_through_elle.csv.
IRF_FUND_TOTAL_WEIGHTS = {
    "BGP": "0.1059", "DLY": "0.0835", "ECA": "0.0063", "EIB": "0.0127", "GPB": "0.0158",
    "GPZ": "0.0811", "GTF": "0.0067", "ICH": "0.0116", "ICN": "0.0004", "IOO": "0.1046",
    "IRB": "0.0981", "NJR": "0.0115", "PGD": "0.0057", "PPI": "0.0817", "PTO": "0.0098",
    "SUA": "0.0285", "TE4": "0.0304", "TMV": "0.0007", "TPF": "0.0392", "ZBJ": "0.0856",
}  # fmt: skip


def test_total_basis_uses_printed_ftd(irf):
    total = {h.held_fund_code: h for h in to_total_basis(irf) if h.held_fund_code}
    assert {c: str(h.weight) for c, h in total.items()} == IRF_FUND_TOTAL_WEIGHTS
    assert all(h.weight_basis is WeightBasis.TOTAL for h in total.values())
    # Sub-funds are 81.98% of IRF's total value.
    assert sum(Decimal(w) for w in IRF_FUND_TOTAL_WEIGHTS.values()) == Decimal("0.8198")


def test_total_basis_derives_missing_ftd(irf):
    # VİOP collateral has no FTD column: value / total value = 11.927.534,70 / 378.395.976,36.
    viop = next(h for h in to_total_basis(irf) if h.row_no == 3)
    assert irf.printed_total_weights[3] is None
    assert viop.weight == Decimal("0.0315")


def test_total_basis_keeps_everything_else(irf):
    for before, after in zip(irf.holdings, to_total_basis(irf), strict=True):
        assert before.model_dump(exclude={"weight", "weight_basis"}) == after.model_dump(
            exclude={"weight", "weight_basis"}
        )


def test_total_basis_without_summary_is_unchanged(irf):
    no_summary = type(irf)(irf.meta, irf.holdings, None, [], irf.printed_total_weights)
    assert to_total_basis(no_summary) == irf.holdings


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        # A future: notional, then three zeros. The value was read as 0,00 (156 rows, #55).
        ("68,850000 86.943.780,00 0,00 0,00 0,00", "86943780.00"),
        # A worthless option: the number in front is its price, not a value.
        ("3,350000 0,000000 0,00 0,00 0,00 0,00", "0.00"),
        ("0,000000 0,00 0,00 0,00", "0.00"),
    ],
)
def test_value_of_a_row_with_zero_weights(numbers, expected):
    row = _Row(1, "F_AKBNK1026", AssetType.DERIVATIVE, [_n(x) for x in numbers.split()])
    value, fpd, ftd = _read_numbers(row, Decimal("530000000"))
    assert (value, fpd, ftd or 0) == (Decimal(expected), 0, 0)


def test_every_irb_future_carries_its_printed_value():
    """Contracts x 100 shares x price is the value the report prints."""
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IRB"])
    result = parse_report(extract_pages(ROOT / row["local_path"]), _meta(row))
    futures = [h for h in result.holdings if h.name.startswith("F_") and h.currency == "TRY"]
    assert len(futures) >= 49
    assert all(h.value > 0 and h.weight == 0 for h in futures)
    akbnk = next(h for h in futures if h.name == "F_AKBNK1026")
    assert akbnk.value == 12628 * 100 * Decimal("68.85") == Decimal("86943780.00")
