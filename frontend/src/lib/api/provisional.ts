// Provisional: replace with generated types when the endpoint exists (SPEC-0004, REQ-14).
//
// Contracts of endpoints that the backend does not have yet:
//   GET  /documents/{id}/pdf                                      (REQ-10)
//   GET  /documents/{id}/runs/{run_id}/corrections                (REQ-11)
//   POST /documents/{id}/runs/{run_id}/holdings/{row_no}/corrections
//   GET  /funds/{fund_code}/exposure?include_graph=true|false     (REQ-12, SPEC-0003 §5.2)

import type { components } from "./schema";

type AssetType = components["schemas"]["AssetType"];
type WeightBasis = components["schemas"]["WeightBasis"];

// --- Corrections (REQ-11) ---

export const CORRECTION_FIELDS = ["value", "weight", "isin", "held_fund_code", "asset_type"] as const;
export type CorrectionField = (typeof CORRECTION_FIELDS)[number];

/** Body of POST .../holdings/{row_no}/corrections. Decimals are strings; weight is a fraction. */
export type CorrectionInput = {
  field: CorrectionField;
  value: string;
  note: string;
};

export type Correction = {
  id: number;
  row_no: number;
  field: CorrectionField;
  old_value: string | null;
  new_value: string;
  note: string;
  created_at: string;
};

// --- Exposure (REQ-12, SPEC-0003 §5.2). Weights are JSON numbers here, not strings. ---

export type ExposureParams = {
  cutoff: number;
  top_k_paths: number;
};

export type ExposureInput = {
  fund_code: string;
  period_end: string | null;
  extraction_run_id: string | null;
  document_id: number | null;
};

export type ExposurePath = {
  /** Node keys, root first, leaf last. */
  path: string[];
  weight: number;
};

export type ExposureKind = "asset" | "unresolved" | "cut_off";

export type Exposure = {
  key: string;
  kind: ExposureKind;
  label: string;
  asset_type: AssetType | null;
  isin: string | null;
  fund_code: string | null;
  currency: string | null;
  weight: number;
  paths: ExposurePath[];
};

export type UnresolvedFund = {
  fund_code: string;
  weight: number;
  reason: "no_report" | "below_cutoff";
};

export type ReviewRowOut = {
  fund_code: string;
  period_end: string;
  row_no: number;
};

export type GraphNode = {
  key: string;
  kind: "fund" | "leaf";
  label: string;
  unresolved: boolean;
};

export type GraphEdge = {
  source: string;
  target: string;
  weight: number;
};

export type ExposureGraph = {
  nodes: GraphNode[];
  edges: GraphEdge[];
};

export type ExposureResponse = {
  root_fund: string;
  reference_date: string | null;
  weight_basis: WeightBasis | null;
  status: "ready" | "not_ready";
  params: ExposureParams;
  inputs: ExposureInput[];
  total: number;
  coverage: number;
  max_date_gap_days: number | null;
  exposures: Exposure[];
  unresolved: UnresolvedFund[];
  review_rows: ReviewRowOut[];
  cycles: string[][];
  warnings: string[];
  graph: ExposureGraph | null;
};
