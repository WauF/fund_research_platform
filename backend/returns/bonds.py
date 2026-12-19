"""Treasury bonds in EVDS: what their names say, and their total return with the coupons added back.

EVDS publishes an indicative value per 100 TL nominal for every calendar day, accrued interest
included. On a coupon day it drops by the coupon (TRT070329T15 on 09.12.2026: 108.46 -> 99.64),
which is a payment, not a loss. The coupon is the rate published for the day before.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

VALUE_CODE = re.compile(r"^TP\.(TR[TDB]\d{6}T\d{2})$")  # the bond itself, not its strips (K, A, F)
_DATES = re.compile(
    r"\(\s*(?:(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2})\.(\d{2})\.(\d{4})"
    r"|(\d{4})-(\d{2})-(\d{2})/(\d{4})-(\d{2})-(\d{2})"
    r"|(\d{2})-(\d{2})-(\d{4})/(\d{2})-(\d{2})-(\d{4}))\s*\)"
)
_TYPE = re.compile(r"\((\d+)([TDB])(A?)([1-4]?)(D?)(OZ)?\)$")  # e.g. 49T4D, 61T2, 8B, 121TDOZ
PERIOD = 364  # days in a coupon year: bonds pay every 91 or 182 days, on the weekday they mature

# A coupon is due on a schedule day; a holiday can move it by a few days.
MAX_DELAY = 5
# The drop is the coupon less a day of interest and the day's price move.
MATCH = (0.5, 1.5)
UNEXPLAINED_DROP = 0.06  # a drop this large and this close to a coupon may be one we don't expect


class BondKind(StrEnum):
    FIXED = "fixed"  # fixed coupons, or none (discount bills)
    FLOATING = "floating"
    UNSUPPORTED = "unsupported"  # CPI-linked, gold, special issues: no usable market value


class CouponMismatch(ValueError):
    """The values and the coupon schedule contradict each other."""


@dataclass(frozen=True)
class Bond:
    isin: str
    issued: date
    matures: date
    kind: BondKind
    coupons_per_year: int

    def coupon_days(self) -> list[date]:
        """Days a coupon is paid while the bond lives; the one at maturity is left out."""
        if not self.coupons_per_year:
            return []
        step = timedelta(days=PERIOD // self.coupons_per_year)
        days = []
        day = self.matures - step
        while day > self.issued:
            days.append(day)
            day -= step
        return days[::-1]


def parse_bond(isin: str, name: str, rate_name: str | None) -> Bond | None:
    """From EVDS's names, e.g. "TRT190128T14 ( 24.01.2024 19.01.2028 ) Değer (49T4D)"."""
    dates, kind = _DATES.search(name), _TYPE.search(name)
    if not dates or not kind:
        return None
    numbers = [int(part) for part in dates.groups() if part]
    if numbers[0] < 1000:  # day first
        d1, m1, y1, d2, m2, y2 = numbers
        numbers = [y1, m1, d1, y2, m2, d2]
    _, letter, gold, count, floating, special = kind.groups()
    cpi_linked = rate_name is not None and "reel" in rate_name.lower()
    if gold or special or cpi_linked or (floating and not count):
        bond_kind = BondKind.UNSUPPORTED
    else:
        bond_kind = BondKind.FLOATING if floating else BondKind.FIXED
    return Bond(
        isin=isin,
        issued=date(*numbers[:3]),
        matures=date(*numbers[3:]),
        kind=bond_kind,
        coupons_per_year=0 if letter == "B" else int(count or 0),
    )


def total_return_index(
    bond: Bond, values: Mapping[date, float], rates: Mapping[date, float]
) -> dict[date, float]:
    """1 TL in the bond, coupons reinvested, up to the day before it matures.

    Raises CouponMismatch instead of guessing a coupon. A coupon-sized drop on another day is only
    doubtful until a coupon has come on its day: after that the schedule is right, and the drop is
    the market (24.03.2026, the first day after a holiday: low-coupon bonds fell 7 %).

    While a coupon is due but not seen yet, the days are left out: the last value may or may not
    still include it.
    """
    days = sorted(day for day in values if bond.issued <= day < bond.matures)
    if not days:
        return {}
    if any(values[day] <= 0 for day in days):
        raise CouponMismatch(f"{bond.isin}: a value is not positive")
    due = [day for day in bond.coupon_days() if day > days[0]]
    index = {days[0]: 1.0}
    level = 1.0
    seen, doubtful = 0, None
    for before, day in zip(days, days[1:], strict=False):
        drop = values[before] - values[day]
        paid = _coupon(bond, rates, day)
        looks_paid = paid > 0 and MATCH[0] * paid <= drop <= MATCH[1] * paid
        waiting = bool(due) and due[0] <= day
        if waiting and (day - due[0]).days > MAX_DELAY:
            raise CouponMismatch(f"{bond.isin}: no coupon visible around {due[0]}")
        if looks_paid and not waiting and drop / values[before] > UNEXPLAINED_DROP:
            doubtful = doubtful or day
        coupon = 0.0
        if waiting and looks_paid:
            coupon = paid
            due.pop(0)
            seen += 1
            waiting = False
        level *= (values[day] + coupon) / values[before]
        if not waiting:
            index[day] = level
    if doubtful and not seen:
        raise CouponMismatch(f"{bond.isin}: the value drops by a coupon on {doubtful}, none is due")
    return index


def _coupon(bond: Bond, rates: Mapping[date, float], day: date) -> float:
    """What a coupon paid on `day` amounts to; 0 if EVDS doesn't say.

    A floating rate is final only on the day before, so an older one is not good enough.
    """
    eve = day - timedelta(days=1)
    if bond.kind is BondKind.FLOATING:
        return rates.get(eve, 0.0)
    known = [d for d in rates if d <= eve]
    return rates[max(known)] if known else 0.0
