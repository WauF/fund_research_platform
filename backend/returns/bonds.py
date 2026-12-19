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
    r"|(\d{4})-(\d{2})-(\d{2})/(\d{4})-(\d{2})-(\d{2}))\s*\)"
)
_TYPE = re.compile(r"\((\d+)([TDB])(A?)([1-4]?)(D?)(OZ)?\)$")  # e.g. 49T4D, 61T2, 8B, 121TDOZ
PERIOD = 364  # days in a coupon year: bonds pay every 91 or 182 days, on the weekday they mature

# A coupon is due on a schedule day; a holiday can move it by a few days.
MAX_DELAY = 5
# The drop is the coupon less a day of interest and the day's price move.
MATCH = (0.5, 1.5)
UNEXPLAINED_DROP = 0.06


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
    d1, m1, y1, d2, m2, y2, *iso = dates.groups()
    parts = (y1, m1, d1, y2, m2, d2) if y1 else tuple(iso)
    numbers = [int(p) for p in parts]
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
    """1 TL in the bond, coupons reinvested. Raises CouponMismatch instead of guessing a coupon."""
    days = sorted(day for day in values if bond.issued <= day <= bond.matures)
    if not days:
        return {}
    if any(values[day] <= 0 for day in days):
        raise CouponMismatch(f"{bond.isin}: a value is not positive")
    due = [day for day in bond.coupon_days() if day > days[0]]
    rate = _last_known(rates, days)
    index = {days[0]: 1.0}
    level = 1.0
    for before, day in zip(days, days[1:], strict=False):
        drop = values[before] - values[day]
        coupon = 0.0
        paid = rate[before] or 0.0
        looks_paid = paid > 0 and MATCH[0] * paid <= drop <= MATCH[1] * paid
        if due and due[0] <= day:
            if looks_paid:
                coupon = paid
                due.pop(0)
            elif (day - due[0]).days >= MAX_DELAY:
                raise CouponMismatch(f"{bond.isin}: no coupon visible around {due[0]}")
        elif looks_paid and drop / values[before] > UNEXPLAINED_DROP:
            raise CouponMismatch(f"{bond.isin}: the value drops by a coupon on {day}, none is due")
        level *= (values[day] + coupon) / values[before]
        index[day] = level
    return index


def _last_known(rates: Mapping[date, float], days: list[date]) -> dict[date, float | None]:
    known = sorted(rates)
    result, i, last = {}, 0, None
    for day in days:
        while i < len(known) and known[i] <= day:
            last = rates[known[i]]
            i += 1
        result[day] = last
    return result
