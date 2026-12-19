"""Which return series stands for each look-through leaf (decision 0016).

| Leaf | Series | Status |
|---|---|---|
| Treasury bond with a value for every week | its own values, coupons added back | observed |
| Younger Treasury bond | own weeks; before those, the closest bond of its kind | proxy |
| Share on Borsa İstanbul | BIST 100 total return index | proxy |
| Repo, money market | BIST TLREF index | proxy |
| Deposit, cash in TL | deposit rate, up to 1 month | proxy |
| Deposit, cash in USD, EUR | exchange rate, without interest | proxy |
| Private bond or lease certificate | BIST TLREF index | proxy |
| Everything else | - | none |
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Any

from returns.bonds import (
    VALUE_CODE,
    Bond,
    BondKind,
    CouponMismatch,
    parse_bond,
    total_return_index,
)
from returns.snapshot import SOURCE, Snapshot, SnapshotError
from returns.weekly import WEEK, fridays, interest_returns, level_returns
from schemas.holding import AssetType

WEEKS = 104
MAX_MATURITY_GAP = timedelta(days=730)  # a bond further away is another kind of risk

SHARES = "TP.MK.G.BILESIK"  # total return: dividends included
OVERNIGHT = "TP.BISTTLREF.KAPANIS"
DEPOSIT = "TP.TRY.MT01"
CURRENCIES = {"USD": "TP.DK.USD.A.YTL", "EUR": "TP.DK.EUR.A.YTL"}
MARKET = {  # what the leaves show the user
    SHARES: "BIST 100 getiri endeksi",
    OVERNIGHT: "BIST TLREF endeksi",
    DEPOSIT: "TL mevduat faizi (1 aya kadar vadeli)",
    CURRENCIES["USD"]: "USD/TRY kuru (faizsiz)",
    CURRENCIES["EUR"]: "EUR/TRY kuru (faizsiz)",
}

_TURKISH_SHARE = re.compile(r"^TR[AE]")
_PRIVATE_DEBT = re.compile(r"^TR([FSP]|D[A-Z])")  # TRD + maturity date is the Treasury's
# Exchange-traded funds that a report prints under shares (SUA and USY: "... GÜMÜŞ BORSA YATIRIM
# FONU"): what they hold may be silver, so the share index must not stand for them.
_FUND_NAME = re.compile(r"BORSA YATIRIM FONU|\bBYF\b|\bETF\b|\bFONU?\b")


class Status(StrEnum):
    OBSERVED = "observed"
    PROXY = "proxy"
    NONE = "none"


@dataclass(frozen=True)
class Leaf:
    """What the choice depends on. One look-through leaf, from a node of the exposure graph."""

    key: str
    label: str = ""
    asset_type: AssetType | None = None
    isin: str | None = None
    currency: str = "TRY"
    residual: bool = False

    @classmethod
    def from_node(cls, key: str, node: Mapping[str, Any]) -> Leaf:
        kind = node.get("asset_type")
        return cls(
            key=key,
            label=node.get("label") or "",
            asset_type=AssetType(kind) if kind else None,
            isin=node.get("isin"),
            currency=node.get("currency") or "TRY",
            residual=bool(node.get("residual")),
        )


@dataclass(frozen=True)
class LeafReturns:
    """returns[i] is the simple TL return of the week that ends on the Friday dates[i]."""

    dates: tuple[date, ...]
    returns: tuple[float | None, ...]
    status: Status
    source: str
    proxy_for: str | None = None  # the series that stands in for the leaf, if status is proxy
    own_weeks: int = 0  # weeks that are the leaf's own, also when the rest is borrowed
    note: str = ""  # why there is no series, or what to know about it


def leaf_returns(
    leaves: Iterable[Leaf], snapshot: Snapshot, end: date, weeks: int = WEEKS
) -> dict[str, LeafReturns]:
    """Leaf key -> its weekly returns, on the same Fridays for all, the last one on or before end.

    Every leaf gets an answer; without a series it is `none`, with the reason in `note`.
    """
    dates = fridays(end, weeks)
    if not (snapshot.start <= dates[0] - WEEK and dates[-1] <= snapshot.end):
        raise SnapshotError(
            f"the return data covers {snapshot.start} to {snapshot.end}, "
            f"not {dates[0] - WEEK} to {dates[-1]}; run scripts.fetch_returns"
        )
    series = _Series(snapshot, dates)
    return {leaf.key: series.of(leaf) for leaf in leaves}


class _Series:
    def __init__(self, snapshot: Snapshot, dates: Sequence[date]) -> None:
        self._snapshot = snapshot
        self._dates = tuple(dates)
        self._market: dict[str, tuple[float | None, ...]] = {}
        self.bonds, self.own, self.broken = self._read_bonds()

    def _until_end(self, code: str) -> dict[date, float]:
        """What was published later must not change the past: not a value, nor a refusal."""
        values = self._snapshot.values.get(code, {})
        return {day: value for day, value in values.items() if day <= self._dates[-1]}

    def _read_bonds(self):
        names = self._snapshot.names
        bonds: dict[str, Bond] = {}
        own: dict[str, tuple[float | None, ...]] = {}
        broken: dict[str, str] = {}
        for code, name in names.items():
            match = VALUE_CODE.match(code)
            if not match:
                continue
            isin = match[1]
            bond = parse_bond(isin, name, names.get(f"{code}.ORAN"))
            if bond is None:
                broken[isin] = "EVDS'teki adı okunamadı"
            elif bond.kind is BondKind.UNSUPPORTED:
                broken[isin] = "TÜFE'ye endeksli, altın ya da özel ihraç: piyasa değeri yok"
            else:
                values = self._until_end(code)
                rates = self._until_end(f"{code}.ORAN")
                bonds[isin] = bond
                try:
                    own[isin] = level_returns(total_return_index(bond, values, rates), self._dates)
                except CouponMismatch:
                    broken[isin] = "EVDS'teki değerler kupon takvimiyle uyuşmuyor"
        return bonds, own, broken

    def of(self, leaf: Leaf) -> LeafReturns:
        if leaf.residual or leaf.asset_type is None:
            return self._none("enstrüman değil")
        match leaf.asset_type:
            case AssetType.DEPOSIT | AssetType.CASH:
                code = DEPOSIT if leaf.currency == "TRY" else CURRENCIES.get(leaf.currency)
                return self._proxy(code) if code else self._none(f"{leaf.currency} için seri yok")
            case AssetType.REPO:  # the ISIN is the collateral's, its price is not our risk
                return self._proxy(OVERNIGHT)
            case AssetType.BOND:
                return self._bond(leaf.isin)
            case AssetType.EQUITY:
                return self._share(leaf)
            case _:
                return self._none("bu tür için getiri serisi yok")

    def _share(self, leaf: Leaf) -> LeafReturns:
        if leaf.isin and not _TURKISH_SHARE.match(leaf.isin):
            return self._none("yabancı ya da pay olmayan kıymet")
        if leaf.currency != "TRY" or _FUND_NAME.search(leaf.label.upper()):
            return self._none("Borsa İstanbul payı değil")
        return self._proxy(SHARES)

    def _bond(self, isin: str | None) -> LeafReturns:
        if isin in self.own or isin in self.bonds:
            return self._treasury(isin)
        if isin in self.broken:
            return self._none(self.broken[isin])
        if isin and _PRIVATE_DEBT.match(isin):
            return self._proxy(
                OVERNIGHT, "özel sektör: kredi ve uzun vadeli faiz riski görünmez, risk düşük çıkar"
            )
        return self._none("bu kıymet EVDS'te yok")

    def _treasury(self, isin: str) -> LeafReturns:
        own = self.own.get(isin, (None,) * len(self._dates))
        own_weeks = sum(r is not None for r in own)
        if own[0] is not None:
            return LeafReturns(self._dates, own, Status.OBSERVED, SOURCE, own_weeks=own_weeks)
        note = self.broken.get(isin, "")
        nearest = self._nearest(self.bonds[isin])
        if nearest:
            # Only the weeks before its own history: a gap later on stays a gap.
            first = next((i for i, r in enumerate(own) if r is not None), len(own))
            filled = self.own[nearest][:first] + own[first:]
            return LeafReturns(self._dates, filled, Status.PROXY, SOURCE, nearest, own_weeks, note)
        if not own_weeks:
            return self._none(note or "yakın vadeli benzer tahvil yok")
        return LeafReturns(
            self._dates, own, Status.OBSERVED, SOURCE, own_weeks=own_weeks,
            note="kısa seri; yakın vadeli benzer tahvil yok",
        )  # fmt: skip

    def _nearest(self, bond: Bond) -> str | None:
        """The bond of the same kind with every week whose maturity is closest."""
        options = [
            (abs(other.matures - bond.matures), isin)
            for isin, other in self.bonds.items()
            if isin != bond.isin
            and other.kind is bond.kind
            and abs(other.matures - bond.matures) <= MAX_MATURITY_GAP
            and isin in self.own
            and None not in self.own[isin]
        ]
        return min(options)[1] if options else None

    def _proxy(self, code: str, note: str = "") -> LeafReturns:
        if code not in self._market:
            convert = interest_returns if code == DEPOSIT else level_returns
            self._market[code] = convert(self._until_end(code), self._dates)
        if not any(r is not None for r in self._market[code]):
            return self._none(f"{MARKET[code]} bu dönemde boş")  # the other leaves still count
        return LeafReturns(
            self._dates, self._market[code], Status.PROXY, SOURCE, MARKET[code], 0, note
        )

    def _none(self, why: str) -> LeafReturns:
        return LeafReturns(self._dates, (None,) * len(self._dates), Status.NONE, "", note=why)
