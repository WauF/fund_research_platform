"""Criterion 2: every fault we say we catch, put into a real report, in one table.

IRB's September report (144 rows: shares, short positions, repo, collateral) is extracted once and
is clean. Each fault is then put into many rows, one at a time. "Caught" means the faulty row, or
the whole report, is flagged; the table at the bottom is what the report may claim.
"""

from collections.abc import Callable, Sequence
from decimal import Decimal

import pytest

from extraction.baseline import parse_report
from extraction.pdf_text import extract_pages
from extraction.validation import validate_report
from schemas.holding import AssetType, Holding
from scripts.ingest_corpus import ROOT, _meta, read_corpus

APPLE = "US0378331005"  # a valid ISIN that IRB doesn't hold
Fault = Callable[[list[Holding], int], list[Holding] | None]  # None: can't happen to this row


def change(**updates) -> Fault:
    def fault(rows: list[Holding], i: int) -> list[Holding] | None:
        new = {k: v(rows[i]) if callable(v) else v for k, v in updates.items()}
        if any(v is None and k != "isin" for k, v in new.items()):
            return None
        rows[i] = rows[i].model_copy(update=new)
        return rows

    return fault


def with_isin(fault: Fault) -> Fault:
    return lambda rows, i: fault(rows, i) if rows[i].isin else None


def swap_isins(rows: list[Holding], i: int) -> list[Holding] | None:
    other = next((j for j, h in enumerate(rows) if h.isin and h.isin != rows[i].isin), None)
    if rows[i].isin is None or other is None:
        return None
    a, b = rows[i].isin, rows[other].isin
    rows[i] = rows[i].model_copy(update={"isin": b})
    rows[other] = rows[other].model_copy(update={"isin": a})
    return rows


def drop(rows: list[Holding], i: int) -> list[Holding]:
    del rows[i]
    return rows


def twice(rows: list[Holding], i: int) -> list[Holding]:
    """The same printed line again as another instrument; the copy takes the row number."""
    original = rows[i].model_copy(update={"row_no": 999})
    rows.insert(0, original)
    return rows


def other_type(h: Holding) -> AssetType:
    return AssetType.BOND if h.asset_type is AssetType.EQUITY else AssetType.EQUITY


# Faults that other checks would also notice (a total that moves): the check meant for them must
# speak up itself, or the table would hold even with that check switched off.
EXPECTED_CODE = {
    "wrong sign": "sign_mismatch",
    "wrong sign of the weight only": "sign_mismatch",
    "broken ISIN": "isin_check_digit",
    "wrong but valid ISIN": "isin_not_in_row",
    "ISINs of two rows swapped": "isin_not_in_row",
    "ISIN lost": "isin_missing",
    "wrong type": "type_mismatch",
    "wrong currency": "currency_mismatch, currency_not_in_row",
    "quote not in the PDF": "quote_not_found",
    "same line twice": "duplicate_row",
}
FAULTS: dict[str, Fault] = {
    "value x10": change(value=lambda h: h.value * 10 or None),
    "value / 10": change(value=lambda h: h.value / 10 or None),
    "wrong sign": change(value=lambda h: -h.value or None, weight=lambda h: -h.weight),
    "wrong sign of the weight only": change(weight=lambda h: -h.weight or None),
    "wrong weight (+1 point)": change(
        weight=lambda h: h.weight + Decimal("0.01") if h.weight else None
    ),
    "broken ISIN": with_isin(
        change(isin=lambda h: h.isin[:-1] + str((int(h.isin[-1]) + 1) % 10) if h.isin else None)
    ),
    "wrong but valid ISIN": with_isin(change(isin=APPLE)),
    "ISINs of two rows swapped": swap_isins,
    "ISIN lost": with_isin(change(isin=None)),
    "wrong type": change(asset_type=other_type),
    "wrong currency": change(currency="USD"),
    "quote not in the PDF": change(quote=lambda h: h.quote + " 1"),
    "same line twice": twice,
}


@pytest.fixture(scope="module")
def irb() -> tuple[list[str], list[Holding], object]:
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IRB"])
    pages = extract_pages(ROOT / row["local_path"])
    result = parse_report(pages, _meta(row))
    return pages, result.holdings, result.summary


def caught(fault: Fault, irb, rows: Sequence[int], code: str | None = None) -> tuple[int, int]:
    pages, holdings, summary = irb
    hits = tried = 0
    for i in rows:
        changed = fault(list(holdings), i)
        if changed is None:
            continue
        tried += 1
        issues = validate_report(changed, summary, pages).issues
        if code:
            hits += any(
                x.code in code.split(", ") and x.row_no == holdings[i].row_no for x in issues
            )
        else:
            hits += any(x.row_no in (None, holdings[i].row_no) for x in issues)
    return hits, tried


def test_the_report_is_clean_without_a_fault(irb):
    pages, holdings, summary = irb
    assert validate_report(holdings, summary, pages).issues == []


@pytest.mark.parametrize("name", FAULTS)
def test_a_fault_in_any_row_is_flagged(name, irb):
    rows = [5, *range(0, len(irb[1]), 6)]  # row 6 has weight 0, so no total gives it away
    hits, tried = caught(FAULTS[name], irb, rows, EXPECTED_CODE.get(name))
    assert tried >= 15  # the fault really was put in
    assert hits == tried


def test_a_dropped_row_is_flagged_however_small(irb):
    """The totals can't see a row under 0.02% of the portfolio; its unused printed line can."""
    pages, holdings, summary = irb
    limit = summary.portfolio_value * Decimal("0.0002")
    # Futures carry a notional value, but weight 0: the totals leave them out whatever it is.
    unseen = (h.asset_type is AssetType.DERIVATIVE or abs(h.value) < limit for h in holdings)
    small = [i for i, out_of_sight in enumerate(unseen) if out_of_sight]
    hits, tried = caught(drop, irb, small[::3])
    assert tried >= 15 and hits == tried
    changed = drop(list(holdings), small[0])
    issues = validate_report(changed, summary, pages).issues
    assert [i.code for i in issues] == ["row_not_extracted"]
    assert holdings[small[0]].quote in issues[0].message
