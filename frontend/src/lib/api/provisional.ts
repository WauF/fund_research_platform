// Provisional: replace with generated types when the endpoint exists (SPEC-0004, REQ-14).
//
// Temporary frontend contract until the review screen switches to the generated correction types:
//   GET  /documents/{id}/runs/{run_id}/corrections                (REQ-11)
//   POST /documents/{id}/runs/{run_id}/holdings/{row_no}/corrections
// Exposure is now a real backend endpoint and comes from the generated OpenAPI types.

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
