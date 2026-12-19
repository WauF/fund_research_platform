"""How much of a fund's look-through has return data, and from which series (#60).

Run from backend/ with the database up; reads only:
    uv run python -m scripts.return_coverage IRF
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from statistics import stdev

from sqlalchemy.orm import sessionmaker

from exposure.lookthrough import look_through
from exposure.service import ExposureNotFoundError, build_fund_graph
from returns.leaves import Leaf, LeafReturns, leaf_returns
from returns.snapshot import SnapshotError, current
from storage.db import get_engine

MIN_WEEKS = 52  # what the risk estimate asks for (#62)


def rows(weights: dict[str, float], found: dict[str, LeafReturns]) -> list[tuple]:
    """(status, series or reason, leaves, weight, gross weight), the largest first."""
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    for key, weight in weights.items():
        r = found[key]
        own = r.status.value == "proxy" and r.proxy_for and r.proxy_for.startswith("TR")
        series = "yakın vadeli tahvil" if own else (r.proxy_for or r.note or "kendi fiyatı")
        groups[r.status.value, series].append(weight)
    table = [(s, n, len(w), sum(w), sum(map(abs, w))) for (s, n), w in groups.items()]
    return sorted(table, key=lambda row: -row[4])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fund")
    code = parser.parse_args(argv).fund.strip().upper()
    try:
        with sessionmaker(get_engine())() as session:
            inputs = build_fund_graph(session, code)
        graph, end = inputs.graph, inputs.reports[code].period_end
        weights = look_through(graph, f"FUND:{code}", cutoff=0).exposures
        leaves = [Leaf.from_node(key, graph.nodes.get(key, {})) for key in weights]
        found = leaf_returns(leaves, current(), end)
    except (ExposureNotFoundError, SnapshotError) as exc:
        print(exc, file=sys.stderr)
        return 1
    dates = next(iter(found.values())).dates
    print(f"{code}, {end}: {len(dates)} weeks, {dates[0]} .. {dates[-1]}\n")
    for status, series, count, weight, _ in rows(weights, found):
        print(f"  {status:9}{weight:9.3%}{count:5}  {series}")
    usable = sum(
        w for k, w in weights.items() if sum(r is not None for r in found[k].returns) >= MIN_WEEKS
    )
    print(f"\n  {usable:.3%} of the fund has at least {MIN_WEEKS} weeks")
    print("\nLargest leaves with a series (weekly standard deviation)")
    shown = [k for k in sorted(weights, key=lambda k: -abs(weights[k])) if found[k].dates]
    for key in [k for k in shown if found[k].status.value != "none"][:25]:
        r = found[key]
        values = [x for x in r.returns if x is not None]
        sd = f"{stdev(values):7.3%}" if len(values) > 1 else "      -"
        print(
            f"  {weights[key]:8.3%}{sd}  {r.status.value:9}{r.own_weeks:4}  {key[:40]:41}"
            f"{r.proxy_for or ''}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
