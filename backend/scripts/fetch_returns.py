"""Download the return data from EVDS into returns/data/ (decision 0016).

Run from backend/, with your own EVDS key as MARKET_DATA_API_KEY in .env:
    uv run python -m scripts.fetch_returns                     # two and a half years up to today
    uv run python -m scripts.fetch_returns --end 2026-12-18

About 30 requests, one second apart. EVDS asks for at most one download a day, so a second run on
the same day stops unless --again is given. Nothing is written unless everything was downloaded.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, date, datetime, timedelta

from returns.bonds import VALUE_CODE, parse_bond
from returns.evds import EvdsClient, EvdsError, api_key
from returns.leaves import MARKET, WEEKS
from returns.snapshot import Snapshot, SnapshotError, load, save

BONDS = "bie_pydibs"
MARKET_GROUPS = ("bie_mkbrgn", "bie_bisttlref", "bie_mt100h", "bie_dkdovytl")
REPORT_AGE = 180  # days: the oldest report date the data has to serve
MAX_EMPTY = 0.1  # share of bonds without any value that may still be normal (just announced)
DAYS = WEEKS * 7 + REPORT_AGE + 14  # the first week starts on the Friday before


def choose(names: dict[str, str], alive: date) -> dict[str, str]:
    """Value and coupon rate of every Treasury bond that matures on or after `alive`.

    All of them, not only those our funds hold: another fund needs no new download, and the file
    says nothing about what we read in a held-out report.
    """
    chosen = {}
    for code, name in names.items():
        if match := VALUE_CODE.match(code):
            bond = parse_bond(match[1], name, None)
            if bond is None or bond.matures >= alive:
                chosen[code] = name
                if (rate := f"{code}.ORAN") in names:
                    chosen[rate] = names[rate]
    return chosen


def download(client: EvdsClient, start: date, end: date, now: datetime) -> Snapshot:
    market = {}
    for group in MARKET_GROUPS:
        market |= client.names(group)
    if missing := MARKET.keys() - market.keys():
        raise EvdsError(f"EVDS no longer lists {', '.join(sorted(missing))}")
    names = {code: market[code] for code in MARKET}
    bonds = choose(client.names(BONDS), end - timedelta(days=REPORT_AGE))
    if not bonds:
        raise EvdsError("EVDS lists no Treasury bond we can use")
    names |= bonds
    # One request per market series: they differ in frequency (daily, business days, weekly), and
    # EVDS answers a mixed request in one common frequency, averaging the finer ones.
    values = client.observations(list(bonds), start, end)
    for code in MARKET:
        values |= client.observations([code], start, end)
    if empty := [code for code in MARKET if not values[code]]:
        raise EvdsError(f"EVDS sent no values for {', '.join(empty)}")
    traded = [code for code in bonds if VALUE_CODE.match(code)]
    if empty := [code for code in traded if not values[code]]:
        if len(empty) > len(traded) * MAX_EMPTY:
            raise EvdsError(f"EVDS sent no values for {len(empty)} of {len(traded)} bonds")
        print(f"no values for {len(empty)} bonds: {', '.join(empty)}", file=sys.stderr)
    return Snapshot(names=names, values=values, start=start, end=end, fetched_at=now)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--end", type=date.fromisoformat, help="last day; today if not given")
    parser.add_argument("--again", action="store_true", help="download a second time today")
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    end = args.end or now.date()
    if end > now.date():
        parser.error("--end is in the future")
    try:
        fetched = load().fetched_at
        if fetched.date() == now.date() and not args.again:
            print("already downloaded today; --again to do it anyway", file=sys.stderr)
            return 1
    except SnapshotError:
        pass  # the first download
    try:
        client = EvdsClient(api_key())
        snapshot = download(client, end - timedelta(days=DAYS), end, now)
    except EvdsError as exc:
        print(f"nothing written: {exc}", file=sys.stderr)
        return 1
    sha256 = save(snapshot)
    count = sum(len(v) for v in snapshot.values.values())
    print(f"{len(snapshot.names)} series, {count} values, {client.requests} requests")
    print(f"sha256 {sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
