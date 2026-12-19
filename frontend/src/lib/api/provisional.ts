// Contracts the backend doesn't serve yet. Each one moves to the generated schema (schema.d.ts)
// when its endpoint exists, and is deleted here.

/**
 * GET /funds/{code}/risk?as_of=&weeks=104 (#62, #70, #94): the risk of the look-through leaves that
 * have weekly TL returns. Numbers are fractions, as in /exposure; variances are weekly.
 * Proposed by Yusuf on #84, with the additions from that review: coverage as fractions, as_of,
 * proxy_for on each leaf, and the correlation grouped by proxy series.
 */
export type RiskSeriesStatus = "observed" | "proxy";

export type RiskLeaf = {
  key: string;
  label: string;
  weight: number;
  status: RiskSeriesStatus;
  /** Where the series comes from, e.g. "TCMB EVDS". */
  source: string;
  /** The series standing in for the leaf (status proxy), e.g. "BIST 100 getiri endeksi". */
  proxy_for: string | null;
  /** Weekly standard deviation of the leaf's returns. */
  volatility: number;
  /** wᵢ(Σw)ᵢ; the contributions add up to variance. Negative: the leaf lowers the risk. */
  contribution: number;
  /** contribution / variance; null when the variance is 0. */
  share: number | null;
};

export type RiskExcluded = {
  key: string;
  label: string;
  weight: number;
  /** no_series: no return series (or status none); short: under 52 weeks; constant: never moves. */
  reason: "no_series" | "short" | "constant";
};

export type RiskCorrelationItem = {
  /** A leaf's key, or PROXY:<series> for the leaves that share one proxy series. */
  key: string;
  label: string;
  weight: number;
  proxy_for: string | null;
  /** How many leaves the item stands for (more than 1 only for a proxy group). */
  members: number;
};

export type RiskResponse = {
  root_fund: string;
  reference_date: string | null;
  as_of: string | null;
  /** The common window of weekly returns (Fridays). */
  start: string | null;
  end: string | null;
  weeks: number;
  /** Weekly σ² = wᵀΣw over the covered leaves; null when nothing could be estimated. */
  variance: number | null;
  volatility: number | null;
  /** σ·√52. */
  annual_volatility: number | null;
  /** Shares of the fund's absolute look-through weight; they add up to 1. */
  coverage: { observed: number; proxy: number; none: number };
  /** Largest contribution first. */
  leaves: RiskLeaf[];
  excluded: RiskExcluded[];
  /** The heaviest items (15–20), proxy groups collapsed; values[i][j] between items i and j. */
  correlation: { items: RiskCorrelationItem[]; values: number[][] };
  source: string;
  warnings: string[];
};
