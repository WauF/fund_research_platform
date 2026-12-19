"""Friday-to-Friday simple returns from daily levels or from interest rates."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

WEEK = timedelta(days=7)
MAX_AGE = 10  # days: a value older than this is missing data, not a long holiday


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
    """Simple interest over each week, at the yearly rate (in %) known when the week began."""
    start = _as_of(rates, [week - WEEK for week in weeks])
    return tuple(None if rate is None else rate / 100 * 7 / 365 for rate in start)
