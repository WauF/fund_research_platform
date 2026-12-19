"""Every kind of leaf gets the series decision 0016 says, on one calendar."""

from datetime import UTC, date, datetime, timedelta

import pytest

from returns.leaves import CURRENCIES, DEPOSIT, MARKET, OVERNIGHT, SHARES, Leaf, leaf_returns
from returns.snapshot import Snapshot, SnapshotError
from schemas.holding import AssetType

START, END = date(2024, 9, 1), date(2026, 9, 30)
DAYS = [START + timedelta(days=i) for i in range((END - START).days + 1)]


def rising(rate: float, since: date = START) -> dict[date, float]:
    return {d: 100 * (1 + rate) ** (d - since).days for d in DAYS if d >= since}


def snapshot(**bonds: tuple[str, dict]) -> Snapshot:
    """bonds: ISIN -> (EVDS's dates and type, values); zero-coupon types keep the test simple."""
    names = dict(MARKET)
    values = {code: rising(0.0001 * i) for i, code in enumerate(MARKET, 1)}
    values[DEPOSIT] = dict.fromkeys(DAYS, 36.5)
    for isin, (what, series) in bonds.items():
        names[f"TP.{isin}"] = f"{isin} {what}"
        values[f"TP.{isin}"] = dict(series)
    return Snapshot(names, values, START, END, datetime(2026, 9, 30, tzinfo=UTC))


OLD = ("( 04.01.2023 05.01.2028 ) Değer (61T)", rising(0.001))
YOUNG_SINCE = date(2026, 3, 4)


def one(leaf: Leaf, data: Snapshot | None = None):
    return leaf_returns([leaf], data or snapshot(), END)[leaf.key]


@pytest.mark.parametrize(
    ("leaf", "series"),
    [
        (Leaf("a", "SAHOL", AssetType.EQUITY, "TRASAHOL91Q5"), SHARES),
        (Leaf("a", "MGROS", AssetType.EQUITY, "TREMGTI00012"), SHARES),
        (Leaf("a", "AKBANK T.A.Ş", AssetType.EQUITY), SHARES),
        (Leaf("a", "TERS REPO", AssetType.REPO, "TRT280531T14"), OVERNIGHT),
        (Leaf("a", "BPP", AssetType.REPO), OVERNIGHT),
        (Leaf("CASH:TRY", "Nakit ve mevduat (TRY)", AssetType.DEPOSIT), DEPOSIT),
        (Leaf("CASH:USD", "", AssetType.CASH, None, "USD"), CURRENCIES["USD"]),
        (Leaf("a", "TRFOSMK22718", AssetType.BOND, "TRFOSMK22718"), OVERNIGHT),
        (Leaf("a", "", AssetType.BOND, "TRDKTLMA2635"), OVERNIGHT),  # private lease certificate
    ],
)
def test_proxies(leaf, series):
    r = one(leaf)
    assert (r.status, r.proxy_for, r.own_weeks) == ("proxy", MARKET[series], 0)
    assert len(r.returns) == len(r.dates) == 104 and None not in r.returns
    assert r.source == "TCMB EVDS"


@pytest.mark.parametrize(
    "leaf",
    [
        # SUA and USY print the silver ETF under shares
        Leaf("a", "QNB FİNANS PORTFÖY GÜMÜŞ BORSA YATIRIM FONU", AssetType.EQUITY),
        Leaf("a", "SCOUT24 HOLDING", AssetType.EQUITY, "DE000A12DM80"),  # printed in TRY
        Leaf("a", "ALTIN", AssetType.EQUITY, "TRXDRP012213"),
        Leaf("a", "NVDA US EQUITY", AssetType.EQUITY, "US67066G1040", "USD"),
        Leaf("a", "PPLT", AssetType.ETF, "US0032601066", "USD"),
        Leaf("a", "", AssetType.BOND, "XS1655085485"),
        Leaf("a", "", AssetType.BOND, "TRT010199T11"),  # Treasury, but EVDS doesn't list it
        Leaf("a", "O_XU030E1026C1775", AssetType.DERIVATIVE),
        Leaf("CASH:GBP", "", AssetType.CASH, None, "GBP"),
        Leaf("a", "Fon düzeyi diğer varlık", AssetType.OTHER, residual=True),
        Leaf("UNRESOLVED:FUND:UP2"),
    ],
)
def test_no_series_is_said_not_guessed(leaf):
    r = one(leaf)
    assert (r.status, r.source, r.proxy_for) == ("none", "", None)
    assert set(r.returns) == {None} and r.note


def test_a_bond_with_every_week_is_observed():
    r = one(Leaf("a", "", AssetType.BOND, "TRT050128T10"), snapshot(TRT050128T10=OLD))
    assert (r.status, r.own_weeks, r.proxy_for) == ("observed", 104, None)
    assert r.returns == pytest.approx([1.001**7 - 1] * 104)


def test_a_repo_does_not_take_its_collaterals_price():
    data = snapshot(TRT050128T10=OLD)
    r = one(Leaf("REPO:TRT050128T10", "", AssetType.REPO, "TRT050128T10"), data)
    assert r.proxy_for == MARKET[OVERNIGHT]


def test_a_young_bond_keeps_its_weeks_and_borrows_the_earlier_ones():
    data = snapshot(
        TRT050128T10=OLD,
        TRT050328T10=("( 04.03.2026 05.03.2028 ) Değer (24T)", rising(0.003, YOUNG_SINCE)),
        TRT050729T10=("( 04.01.2023 05.07.2029 ) Değer (85T)", rising(0.009)),  # further away
    )
    r = one(Leaf("a", "", AssetType.BOND, "TRT050328T10"), data)
    assert (r.status, r.proxy_for, r.own_weeks) == ("proxy", "TRT050128T10", 29)
    assert r.returns[:75] == pytest.approx([1.001**7 - 1] * 75)
    assert r.returns[75:] == pytest.approx([1.003**7 - 1] * 29)


def test_a_floating_bond_never_borrows_from_a_fixed_one():
    floating = ("( 04.03.2026 05.03.2028 ) Değer (24T4D)", {})
    r = one(
        Leaf("a", "", AssetType.BOND, "TRT050328T10"),
        snapshot(TRT050128T10=OLD, TRT050328T10=floating),
    )
    assert r.status == "none" and "benzer tahvil yok" in r.note


def test_a_short_bond_without_a_neighbour_stays_short():
    data = snapshot(TRT050328T10=("( 04.03.2026 05.03.2028 ) Değer (24T)", rising(0, YOUNG_SINCE)))
    r = one(Leaf("a", "", AssetType.BOND, "TRT050328T10"), data)
    assert (r.status, r.own_weeks, r.returns[0]) == ("observed", 29, None)
    assert "kısa seri" in r.note


def test_a_bond_whose_coupons_dont_fit_is_not_observed_and_lends_nothing():
    coupon = "( 04.01.2023 05.01.2028 ) Değer (61T2)"
    young = ("( 04.03.2026 05.03.2028 ) Değer (24T)", rising(0.003, YOUNG_SINCE))
    data = snapshot(TRT050128T18=(coupon, rising(0.001)), TRT050328T10=young)
    data.names["TP.TRT050128T18.ORAN"] = "Kupon Faiz Oranı (61T2)"
    data.values["TP.TRT050128T18.ORAN"] = dict.fromkeys(DAYS, 10.0)  # but the value never drops
    found = leaf_returns(
        [Leaf(i, "", AssetType.BOND, i) for i in ("TRT050128T18", "TRT050328T10")], data, END
    )
    assert found["TRT050128T18"].status == "none"
    assert found["TRT050328T10"].proxy_for is None


def test_cpi_linked_bonds_are_not_used():
    data = snapshot(TRT190728T34=("( 26.07.2023 19.07.2028 ) Değer (61T2D)", rising(0.001)))
    data.names["TP.TRT190728T34.ORAN"] = "Reel Kupon Oranı (61T2D)"
    r = one(Leaf("a", "", AssetType.BOND, "TRT190728T34"), data)
    assert r.status == "none" and "TÜFE" in r.note


def test_a_window_outside_the_data_is_an_error_not_empty_returns():
    with pytest.raises(SnapshotError, match="fetch_returns"):
        leaf_returns([], snapshot(), END + timedelta(days=7))
    with pytest.raises(SnapshotError, match="fetch_returns"):
        leaf_returns([], snapshot(), END, weeks=200)


def test_a_leaf_is_read_from_a_graph_node():
    node = {"label": "X", "asset_type": "bond", "isin": "TRT1", "currency": "TRY", "residual": True}
    assert Leaf.from_node("k", node) == Leaf("k", "X", AssetType.BOND, "TRT1", "TRY", True)
    assert Leaf.from_node("UNRESOLVED:FUND:UP2", {}).asset_type is None


def test_what_is_published_later_cannot_change_the_past():
    leaf = Leaf("a", "", AssetType.BOND, "TRT050128T10")
    data = snapshot(TRT050128T10=OLD)
    end = date(2026, 9, 4)
    before = leaf_returns([leaf], data, end)
    data.values["TP.TRT050128T10"][date(2026, 9, 10)] = 0.0  # would refuse the whole bond
    assert leaf_returns([leaf], data, end) == before


def test_only_the_weeks_before_a_bonds_history_are_borrowed():
    gap = {d: v for d, v in rising(0.003, YOUNG_SINCE).items() if d.month != 7}
    data = snapshot(TRT050128T10=OLD, TRT050328T10=("( 04.03.2026 05.03.2028 ) Değer (24T)", gap))
    r = one(Leaf("a", "", AssetType.BOND, "TRT050328T10"), data)
    assert None not in r.returns[:75]
    missing = [d for d, x in zip(r.dates, r.returns, strict=True) if x is None]
    assert (missing[0], missing[-1], len(missing)) == (date(2026, 7, 10), date(2026, 8, 7), 5)


def test_a_treasury_lease_certificate_evds_lacks_is_not_called_private():
    r = one(Leaf("a", "", AssetType.BOND, "TRD080927T34"))
    assert (r.status, r.proxy_for) == ("none", None)


def test_one_empty_market_series_leaves_the_others_alone():
    data = snapshot()
    data.values[SHARES] = {END: 100.0}
    share = Leaf("share", "SAHOL", AssetType.EQUITY, "TRASAHOL91Q5")
    found = leaf_returns([share, Leaf("repo", "BPP", AssetType.REPO)], data, END)
    assert (found["share"].status, found["repo"].status) == ("none", "proxy")
    assert "boş" in found["share"].note
