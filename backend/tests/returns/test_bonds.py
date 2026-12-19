"""Coupons, on values EVDS published (TCMB EVDS, bie_pydibs, read on 19.12.2026)."""

from datetime import date, timedelta

import pytest

from returns.bonds import BondKind, CouponMismatch, parse_bond, total_return_index

QUARTERLY = "TRT190128T14 ( 24.01.2024 19.01.2028 ) Değer (49T4D)"


def daily(first: str, *values: float) -> dict[date, float]:
    start = date.fromisoformat(first)
    return {start + timedelta(days=i): v for i, v in enumerate(values)}


@pytest.mark.parametrize(
    ("name", "rate_name", "kind", "coupons"),
    [
        (QUARTERLY, "… Kupon Faiz Oranı (49T4D)", BondKind.FLOATING, 4),
        ("TRT1 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None, BondKind.FIXED, 2),
        ("TRD1 ( 26.01.2022 20.01.2027 ) Değer (61D2D)", None, BondKind.FLOATING, 2),
        ("TRB1 ( 17.06.2026 10.02.2027 ) Değer (8B)", None, BondKind.FIXED, 0),
        ("TRT1 ( 07.01.2026 06.01.2027 ) Değer (12T)", None, BondKind.FIXED, 0),
        ("TRT1 (2017-03-08/2027-02-24) Deger (121T2)", None, BondKind.FIXED, 2),
        ("TRT1 ( 26.07.2023 19.07.2028 ) Değer (61T2D)", "Reel Kupon Oranı", "unsupported", 2),
        ("TRT1 ( 20.05.2020 08.05.2030 ) Değer (121TDOZ)", "Diğer", "unsupported", 0),
        ("TRT1 ( 20.05.2020 08.05.2030 ) Değer (24TA2)", None, "unsupported", 2),
    ],
)
def test_the_name_says_what_the_bond_is(name, rate_name, kind, coupons):
    bond = parse_bond("X", name, rate_name)
    assert (bond.kind, bond.coupons_per_year) == (kind, coupons)


def test_dates_are_read_from_both_spellings():
    bond = parse_bond("X", "TRT1 (2017-03-08/2027-02-24) Deger (121T2)", None)
    assert (bond.issued, bond.matures) == (date(2017, 3, 8), date(2027, 2, 24))
    old = parse_bond("X", "TRT1 (14-08-2013/02-08-2023) Deger (121T2D)", None)
    assert (old.issued, old.matures) == (date(2013, 8, 14), date(2023, 8, 2))
    assert parse_bond("X", "a name we don't know", None) is None


def test_the_schedule_hits_the_coupon_days_evds_shows():
    days = parse_bond("X", QUARTERLY, None).coupon_days()
    assert {date(2025, 7, 23), date(2026, 10, 21)} <= set(days)
    assert len(days) == 15  # 16 quarters; the last coupon comes with the principal


def test_a_floating_coupon_is_added_back():
    """23.07.2025: the value falls 12 %, the bond doesn't. The rate became final the day before."""
    bond = parse_bond("X", QUARTERLY, None)
    values = daily("2025-07-20", 111.06, 111.17, 112.50, 99.25, 99.43)
    rates = daily("2025-07-20", 12.21, 12.21, 12.63, 11.36, 11.36)

    index = total_return_index(bond, values, rates)

    paid = index[date(2025, 7, 23)] / index[date(2025, 7, 22)]
    assert paid == pytest.approx((99.25 + 12.63) / 112.50)
    assert index[date(2025, 7, 24)] == pytest.approx(112.50 / 111.06 * paid * 99.43 / 99.25)


def test_a_fixed_coupon_is_added_back_though_its_rate_never_changes():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    values = daily("2026-07-20", 81.42, 81.28, 72.84, 72.89)
    index = total_return_index(bond, values, daily("2026-07-20", *[8.65] * 4))
    assert index[date(2026, 7, 23)] == pytest.approx(
        81.28 / 81.42 * (72.84 + 8.65) / 81.28 * 72.89 / 72.84
    )


def test_a_coupon_paid_after_a_holiday_is_still_found():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    values = daily("2026-07-21", 81.28, 81.36, 81.44, 73.00)  # two days late
    index = total_return_index(bond, values, daily("2026-07-21", *[8.65] * 4))
    assert index[date(2026, 7, 24)] == pytest.approx((73.00 + 8.65) / 81.28)


def test_a_coupon_day_without_a_drop_is_refused():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    values = daily("2026-07-20", *[81.0] * 10)
    with pytest.raises(CouponMismatch, match="no coupon visible"):
        total_return_index(bond, values, daily("2026-07-20", *[8.65] * 10))


def test_a_coupon_sized_drop_on_another_day_is_refused():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    with pytest.raises(CouponMismatch, match="none is due"):
        total_return_index(bond, daily("2026-06-01", 81.0, 72.5), daily("2026-06-01", 8.65, 8.65))


def test_a_crash_is_not_taken_for_a_coupon_once_the_schedule_is_proven():
    """24.03.2026: TRT131032T13 fell 48.946 -> 45.496, more than half its 5.20 coupon."""
    bond = parse_bond("X", "TRT131032T13 ( 26.10.2022 13.10.2032 ) Değer (121T2)", None)
    coupon_day = next(d for d in bond.coupon_days() if d > date(2025, 9, 1))
    values = {coupon_day - timedelta(days=1): 52.0, coupon_day: 47.0}
    values |= {date(2026, 3, 23): 48.946, date(2026, 3, 24): 45.496}
    index = total_return_index(bond, values, {coupon_day - timedelta(days=1): 5.2})
    assert index[date(2026, 3, 24)] / index[date(2026, 3, 23)] == pytest.approx(45.496 / 48.946)


def test_a_bad_day_in_the_market_stays_a_loss():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    values = daily("2026-06-01", 81.0, 77.0)  # -4,9 %
    index = total_return_index(bond, values, daily("2026-06-01", 8.65, 8.65))
    assert index[date(2026, 6, 2)] == pytest.approx(77 / 81)


def test_days_after_maturity_and_unusable_values():
    bond = parse_bond("X", "TRB1 ( 17.06.2026 10.02.2027 ) Değer (8B)", None)
    assert total_return_index(bond, daily("2027-02-11", 100.0), {}) == {}
    with pytest.raises(CouponMismatch, match="not positive"):
        total_return_index(bond, daily("2026-07-01", 90.0, 0.0), {})


def test_a_floating_coupon_needs_the_final_rate():
    """12.21 was the rate until the day before; the coupon paid was 12.63."""
    bond = parse_bond("X", QUARTERLY, None)
    values = daily("2025-07-20", 111.06, 111.17, 112.50, 99.25, 99.43)
    rates = daily("2025-07-20", 12.21, 12.21)  # 22.07 missing
    index = total_return_index(bond, values, rates)
    assert max(index) == date(2025, 7, 22)  # nothing after it, rather than a 10 % loss
    values |= daily("2025-07-25", *[99.5] * 5)
    with pytest.raises(CouponMismatch, match="no coupon visible"):
        total_return_index(bond, values, rates)


def test_a_coupon_seen_much_too_late_is_refused():
    bond = parse_bond("X", "TRT190728T18 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    values = {date(2026, 7, 21): 81.28, date(2026, 8, 5): 73.0}
    with pytest.raises(CouponMismatch, match="no coupon visible"):
        total_return_index(bond, values, {date(2026, 7, 21): 8.65})


def test_the_last_payment_is_not_a_loss():
    bond = parse_bond("X", "TRT1 ( 26.07.2023 19.07.2028 ) Değer (61T2)", None)
    index = total_return_index(
        bond, daily("2028-07-17", 112.0, 112.1, 100.0), daily("2028-07-17", *[12.0] * 3)
    )
    assert max(index) == date(2028, 7, 18)
