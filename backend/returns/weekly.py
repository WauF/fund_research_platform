"""Friday-to-Friday simple returns from daily levels or from interest rates."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

WEEK = timedelta(days=7)
# Days a value may be old on a Friday. Covers a holiday, and is short enough that one value never
# ends two weeks: that would be a made-up 0 % and then two weeks' move in one.
MAX_AGE = 4


def fridays(end: date, weeks: int) -> tuple[date, ...]:
    """The last `weeks` Fridays up to and including `end`."""
    if weeks < 1:
        raise ValueError("weeks must be at least 1")
    last = end - timedelta(days=(end.weekday() - 4) % 7)
    return tuple(last - WEEK * i for i in reversed(range(weeks)))


def _as_of(values: Mapping[date, float], days: Sequence[date]) -> list[float | None]:
    """For each day, the last value on or before it."""
    known = sorted(values)
    found = []
    for day in days:
        i = bisect_right(known, day)
        fresh = i and (day - known[i - 1]).days <= MAX_AGE
        found.append(values[known[i - 1]] if fresh else None)
    return found


def level_returns(levels: Mapping[date, float], weeks: Sequence[date]) -> tuple[float | None, ...]:
    """Return over each week that ends on a given Friday; None if either end has no level."""
    start = _as_of(levels, [week - WEEK for week in weeks])
    end = _as_of(levels, weeks)
    return tuple(b / a - 1 if a and b else None for a, b in zip(start, end, strict=True))


def interest_returns(
    rates: Mapping[date, float], weeks: Sequence[date]
) -> tuple[float | None, ...]:
    """Interest over each week, at the rate of new deposits on the Friday it began.

    `rates` are compound yearly rates in %, as TCMB calculates its weighted average deposit rates.
    They are published a week later, so this is what a deposit earned, not what was known then.
    """
    start = _as_of(rates, [week - WEEK for week in weeks])
    return tuple(None if rate is None else (1 + rate / 100) ** (7 / 365) - 1 for rate in start)
