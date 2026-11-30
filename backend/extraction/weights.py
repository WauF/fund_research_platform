"""Store weights on the fund total value (FTD), as look-through needs (decision 0009).

Validation runs on the weights as the report prints them, usually FPD (share of the portfolio
value), where the weights of all rows must add up to 1. The records are then stored on FTD: a
parent fund owns a share of the child fund's total value, not of its portfolio.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from schemas.holding import AssetType, Holding, ReportSummary, WeightBasis

FOUR_PLACES = Decimal("0.0001")  # weights are printed with 2 decimals of a percent


def to_total_basis(
    holdings: Sequence[Holding],
    summary: ReportSummary | None,
    printed_total: Mapping[int, Decimal | None] | None = None,
) -> list[Holding]:
    """The holdings with weights of the fund total value. Run validation (on FPD) first.

    - total rows are kept as they are;
    - portfolio rows take the printed FTD weight if the extractor read one (printed_total, by
      row_no; the baseline does), otherwise value / total value, rounded to 4 places;
    - derivative rows without a printed FTD scale their own weight (FPD x portfolio / total):
      their value is not value / base (validation leaves them out of the sums too), and a template
      that prints the notional amount would otherwise get a weight of notional / total. In the
      standard template the two agree: 163 derivative rows, value / total value at most 0.0001;
    - unknown rows cannot be converted and are kept: the caller must not use them for look-through.
    Without a summary there is no total value, so the records are returned unchanged.
    The status of each row (from validation) is kept.
    """
    if summary is None:
        return list(holdings)
    printed_total = printed_total or {}
    converted = []
    for h in holdings:
        if h.weight_basis is not WeightBasis.PORTFOLIO:
            converted.append(h)
            continue
        weight = printed_total.get(h.row_no)
        if weight is None and h.asset_type is AssetType.DERIVATIVE:
            weight = (h.weight * summary.portfolio_share()).quantize(FOUR_PLACES)
        elif weight is None:
            weight = (h.value / summary.total_value).quantize(FOUR_PLACES)
        converted.append(h.model_copy(update={"weight": weight, "weight_basis": WeightBasis.TOTAL}))
    return converted


# Same tolerance as validation's row check (extraction.validation.ROW_WEIGHT_TOLERANCE).
BASIS_TOLERANCE = Decimal("0.0005")


def infer_basis(holdings: Sequence[Holding], summary: ReportSummary | None) -> list[Holding]:
    """Give rows of unknown basis the basis their printed weights fit: FPD or FTD.

    Most templates other than the standard one print a single "Oran (%)" column without saying
    which base it is a share of, so the model must answer "unknown" (it copies, it does not
    compute). The arithmetic is done here instead, once per report (one report, one basis):
    - only rows with basis unknown are considered and changed; derivatives and 0-weight rows
      do not vote (their weight is not value / base);
    - a base wins if more rows fit it (|value / base - weight| within the tolerance) than the
      other base, and at least half of the voting rows fit it; on a tie, the smaller total error;
    - otherwise the rows stay unknown and cannot reach look-through.
    Rows that do not fit the chosen base keep it all the same: validation then flags them.
    Decision 0013. The model's own answer (basis "unknown") stays in the run's raw_output, so the
    inference can be seen afterwards.
    """
    unknown = [h for h in holdings if h.weight_basis is WeightBasis.UNKNOWN]
    if summary is None or not unknown:
        return list(holdings)
    bases = {WeightBasis.PORTFOLIO: summary.portfolio_value, WeightBasis.TOTAL: summary.total_value}
    voters = [h for h in unknown if h.asset_type is not AssetType.DERIVATIVE and h.weight != 0]
    if not voters:
        return list(holdings)

    def fit(base: Decimal) -> tuple[int, Decimal]:
        errors = [abs(h.value / base - h.weight) for h in voters]
        return sum(e <= BASIS_TOLERANCE for e in errors), sum(errors, Decimal(0))

    scores = {basis: fit(base) for basis, base in bases.items() if base}
    if not scores:
        return list(holdings)
    best = max(scores, key=lambda b: (scores[b][0], -scores[b][1]))
    if scores[best][0] * 2 < len(voters):
        return list(holdings)
    return [
        h.model_copy(update={"weight_basis": best}) if h.weight_basis is WeightBasis.UNKNOWN else h
        for h in holdings
    ]
