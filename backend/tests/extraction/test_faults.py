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


def other_type(h: Holding) -> AssetType:
    return AssetType.BOND if h.asset_type is AssetType.EQUITY else AssetType.EQUITY


FAULTS: dict[str, Fault] = {
    "value x10": change(value=lambda h: h.value * 10 or None),
    "value / 10": change(value=lambda h: h.value / 10 or None),
    "wrong sign": change(value=lambda h: -h.value or None, weight=lambda h: -h.weight),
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
}


@pytest.fixture(scope="module")
def irb() -> tuple[list[str], list[Holding], object]:
    [row] = read_corpus(ROOT / "data" / "corpus.csv", ["IRB"])
    pages = extract_pages(ROOT / row["local_path"])
    result = parse_report(pages, _meta(row))
    return pages, result.holdings, result.summary


def caught(fault: Fault, irb, rows: Sequence[int]) -> tuple[int, int]:
    pages, holdings, summary = irb
    hits = tried = 0
    for i in rows:
        changed = fault(list(holdings), i)
        if changed is None:
            continue
        tried += 1
        issues = validate_report(changed, summary, pages).issues
        hits += any(issue.row_no in (None, holdings[i].row_no) for issue in issues)
    return hits, tried


def test_the_report_is_clean_without_a_fault(irb):
    pages, holdings, summary = irb
    assert validate_report(holdings, summary, pages).issues == []


@pytest.mark.parametrize("name", FAULTS)
def test_a_fault_in_any_row_is_flagged(name, irb):
    hits, tried = caught(FAULTS[name], irb, range(0, len(irb[1]), 6))
    assert tried >= 15  # the fault really was put in
    assert hits == tried


def test_a_dropped_row_is_flagged_if_it_moves_the_total(irb):
    """Small rows can't be seen in the total: 0.02% of the portfolio value is the limit."""
    _, holdings, summary = irb
    big = [i for i, h in enumerate(holdings) if abs(h.value) / summary.portfolio_value > 0.0003]
    small = [i for i in range(len(holdings)) if i not in big]
    hits, tried = caught(drop, irb, big[::4])
    assert tried >= 15 and hits == tried
    hits, tried = caught(drop, irb, small)
    assert hits < tried  # known limit, written down rather than claimed
