"""The return data in the repo: complete for the September reports, and it says what we know."""

from datetime import date

from returns.leaves import MARKET, SHARES, Leaf, leaf_returns
from returns.snapshot import current
from returns.weekly import fridays, level_returns
from schemas.holding import AssetType

SEPTEMBER = date(2026, 9, 30)


def test_every_market_series_has_all_104_weeks():
    leaves = [
        Leaf("share", "SAHOL", AssetType.EQUITY, "TRASAHOL91Q5"),
        Leaf("repo", "BPP", AssetType.REPO),
        Leaf("deposit", "", AssetType.DEPOSIT),
        Leaf("usd", "", AssetType.CASH, None, "USD"),
        Leaf("eur", "", AssetType.CASH, None, "EUR"),
    ]
    found = leaf_returns(leaves, current(), SEPTEMBER)
    assert {r.proxy_for for r in found.values()} == set(MARKET.values())
    assert all(None not in r.returns for r in found.values())


def test_the_crash_of_march_2025_is_there():
    week = (date(2025, 3, 21),)
    (shares,) = level_returns(current().values[SHARES], week)
    assert -0.18 < shares < -0.15


def test_held_bonds_are_observed_or_borrow_from_a_neighbour():
    isins = ("TRT010328T12", "TRT090130T12", "TRT131032T13")  # old, young, low coupon
    found = leaf_returns([Leaf(i, "", AssetType.BOND, i) for i in isins], current(), SEPTEMBER)
    assert [found[i].status for i in isins] == ["observed", "proxy", "observed"]
    assert found["TRT090130T12"].own_weeks == 36
    for r in found.values():
        assert None not in r.returns
        assert all(-0.12 < x < 0.12 for x in r.returns)  # no coupon booked as a loss


def test_the_window_is_the_one_the_october_slide_promised():
    weeks = fridays(SEPTEMBER, 104)
    assert (weeks[0], weeks[-1]) == (date(2024, 10, 4), date(2026, 9, 25))
