"""Risk of a fund's look-through leaves over HTTP (#62, #70, #94).

GET /funds/{code}/risk joins three pieces that exist on their own: the look-through weights
(exposure.service, the same report choice as /exposure), each leaf's weekly TL returns from the
EVDS snapshot in the repo (returns.leaves, decision 0016), and the covariance math
(exposure.risk.estimate_risk). The answer is the shape agreed on #94: coverage as fractions,
proxy_for on each leaf, and the correlation with the leaves that share one proxy series collapsed
into one item, because their correlation is 1 by construction, not a measurement.
"""

from __future__ import annotations

from math import isfinite
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from exposure.lookthrough import look_through
from exposure.risk import ReturnSeries, RiskResult, SeriesStatus, estimate_risk
from exposure.service import ExposureGraphInput, ExposureNotFoundError, build_fund_graph
from returns import snapshot as return_data
from returns.leaves import Leaf, LeafReturns, leaf_returns
from storage.db import get_session

router = APIRouter(prefix="/funds", tags=["risk"])
SessionDep = Annotated[Session, Depends(get_session)]
TOP_ITEMS = 20


class RiskLeafOut(BaseModel):
    key: str
    label: str
    weight: float
    status: Literal["observed", "proxy"]
    source: str
    proxy_for: str | None
    volatility: float  # weekly standard deviation
    contribution: float  # wᵢ(Σw)ᵢ; they add up to variance
    share: float | None  # contribution / variance; None when the variance is 0


class RiskExcludedOut(BaseModel):
    key: str
    label: str
    weight: float
    reason: Literal["no_series", "short", "constant"]


class RiskCorrelationItem(BaseModel):
    key: str  # a leaf's key, or PROXY:<series> for the leaves sharing one proxy series
    label: str
    weight: float
    proxy_for: str | None
    members: int


class RiskCorrelation(BaseModel):
    items: list[RiskCorrelationItem]
    values: list[list[float]]


class RiskCoverage(BaseModel):
    """Shares of the fund's absolute look-through weight; they add up to 1."""

    observed: float
    proxy: float
    none: float


class RiskResponse(BaseModel):
    root_fund: str
    reference_date: str | None
    as_of: str | None
    start: str | None
    end: str | None
    weeks: int
    variance: float | None  # weekly σ² = wᵀΣw over the covered leaves
    volatility: float | None
    annual_volatility: float | None  # σ·√52
    coverage: RiskCoverage
    leaves: list[RiskLeafOut]
    excluded: list[RiskExcludedOut]
    correlation: RiskCorrelation
    source: str
    warnings: list[str]


def _label(inputs: ExposureGraphInput, key: str) -> str:
    data = inputs.graph.nodes.get(key.removeprefix("UNRESOLVED:"), {})
    return str(data.get("label") or key.split(":", 1)[-1])


def _series(found: LeafReturns) -> ReturnSeries:
    return ReturnSeries(
        dates=found.dates,
        returns=found.returns,
        status=SeriesStatus(found.status.value),
        source=found.source,
        proxy_for=found.proxy_for,
    )


def _correlation(
    inputs: ExposureGraphInput,
    result: RiskResult,
    found: dict[str, LeafReturns],
) -> RiskCorrelation:
    """The heaviest items, leaves on one proxy series collapsed, over the estimate's window."""
    groups: dict[str, dict] = {}
    for leaf in result.leaves:
        proxy_for = found[leaf.key].proxy_for
        group = f"PROXY:{proxy_for}" if leaf.status is SeriesStatus.PROXY else leaf.key
        # A younger bond borrows a nearby bond's weeks, so it isn't the same series: keep it apart.
        if proxy_for and proxy_for.startswith("TR"):
            group = leaf.key
        item = groups.setdefault(
            group,
            {
                "key": group,
                "label": proxy_for if group.startswith("PROXY:") else _label(inputs, leaf.key),
                "weight": 0.0,
                "proxy_for": proxy_for,
                "members": 0,
                "series": leaf.key,
            },
        )
        item["weight"] += leaf.weight
        item["members"] += 1
    top = sorted(groups.values(), key=lambda item: -abs(item["weight"]))[:TOP_ITEMS]
    if len(top) < 2:
        return RiskCorrelation(items=[], values=[])
    window = [d for d in found[top[0]["series"]].dates if result.start <= d <= result.end]
    columns = []
    for item in top:
        by_date = dict(zip(found[item["series"]].dates, found[item["series"]].returns, strict=True))
        columns.append([by_date.get(d) for d in window])
    rows = [i for i in range(len(window)) if all(column[i] is not None for column in columns)]
    matrix = np.array([[column[i] for i in rows] for column in columns], dtype=float)
    values = np.corrcoef(matrix) if len(rows) > 1 else np.full((len(top), len(top)), np.nan)
    clean = [[float(np.clip(v, -1, 1)) if isfinite(v) else 0.0 for v in row] for row in values]
    for i in range(len(top)):
        clean[i][i] = 1.0
    items = [
        RiskCorrelationItem(**{k: v for k, v in item.items() if k != "series"}) for item in top
    ]
    return RiskCorrelation(items=items, values=clean)


@router.get(
    "/{fund_code}/risk",
    response_model=RiskResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "No reviewed report for the fund"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "The return data isn't there"},
    },
)
def get_fund_risk(
    fund_code: Annotated[str, Path(pattern=r"^[A-Z0-9]{2,6}$")],
    session: SessionDep,
    weeks: Annotated[int, Query(ge=52, le=260)] = 104,
) -> RiskResponse:
    """Weekly TL risk of the leaves that have returns. Never the fund's total risk."""
    try:
        inputs = build_fund_graph(session, fund_code)
    except ExposureNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    root = inputs.reports[fund_code]
    weights = look_through(inputs.graph, f"FUND:{fund_code}", cutoff=0).exposures
    leaves = [
        Leaf.from_node(key, inputs.graph.nodes.get(key.removeprefix("UNRESOLVED:"), {}))
        if not key.startswith("UNRESOLVED:")
        else Leaf(key=key)
        for key in weights
    ]
    try:
        found = leaf_returns(leaves, return_data.current(), root.period_end, weeks)
    except return_data.SnapshotError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    series = {key: _series(r) for key, r in found.items() if r.status.value != "none"}
    result = estimate_risk(weights, series)

    total = result.total_weight or 1.0
    coverage = RiskCoverage(
        observed=result.coverage[SeriesStatus.OBSERVED] / total,
        proxy=result.coverage[SeriesStatus.PROXY] / total,
        none=result.coverage[SeriesStatus.NONE] / total,
    )
    excluded = sorted(
        (
            RiskExcludedOut(
                key=key, label=_label(inputs, key), weight=weights[key], reason=reason.value
            )
            for key, reason in result.excluded.items()
        ),
        key=lambda row: (-abs(row.weight), row.key),
    )
    return RiskResponse(
        root_fund=fund_code,
        reference_date=root.period_end.isoformat(),
        as_of=None,
        start=result.start.isoformat() if result.start else None,
        end=result.end.isoformat() if result.end else None,
        weeks=result.weeks,
        variance=result.variance,
        volatility=result.volatility,
        annual_volatility=result.annual_volatility,
        coverage=coverage,
        leaves=[
            RiskLeafOut(
                key=leaf.key,
                label=_label(inputs, leaf.key),
                weight=leaf.weight,
                status=leaf.status.value,
                source=leaf.source,
                proxy_for=found[leaf.key].proxy_for,
                volatility=leaf.volatility,
                contribution=leaf.contribution,
                share=leaf.share,
            )
            for leaf in result.leaves
        ],
        excluded=excluded,
        correlation=_correlation(inputs, result, found),
        source=return_data.SOURCE,
        warnings=result.warnings,
    )
