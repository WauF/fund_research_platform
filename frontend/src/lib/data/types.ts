// Types that pages use. The same types come from the mock and the backend implementation
// (SPEC-0004, REQ-08). Existing endpoints: generated from the OpenAPI document (REQ-13).
import type { components } from "@/lib/api/schema";

type Schemas = components["schemas"];

export type DocumentOut = Schemas["DocumentOut"];
export type DocumentPage = Schemas["DocumentPage"];
export type RunOut = Schemas["RunOut"];
export type IssueOut = Schemas["IssueOut"];
export type Holding = Schemas["Holding"];
export type HoldingsOut = Schemas["HoldingsOut"];
export type ReportSummary = Schemas["ReportSummary"];
export type AssetType = Schemas["AssetType"];
export type RecordStatus = Schemas["Status"];
export type WeightBasis = Schemas["WeightBasis"];
export type ExposureResponse = Schemas["ExposureResponse"];
export type Exposure = Schemas["ExposureOut"];
export type ExposureGraph = Schemas["ExposureGraph"];
export type ExposureAnalytics = Schemas["ExposureAnalytics"];
export type FundOverlap = Schemas["FundOverlapOut"];
export type FundPeriods = Schemas["FundPeriods"];

// Saved results (#93).
export type Snapshot = Schemas["Snapshot"];
export type SnapshotSummary = Schemas["SnapshotSummary"];
export type SnapshotInput = Schemas["SnapshotInput"];

export type ExposureOptions = {
  includeGraph: boolean;
  compareWith?: string;
  /** YYYY-MM-DD: the root report whose period ends closest to this date (#92). */
  asOf?: string;
};

// Reviewers' decisions (#33). A resolution is a CorrectionOut with field null: nothing changed,
// the issue was reviewed. row_no null: the report as a whole.
export type CorrectionField = Schemas["CorrectionField"];
export type Correction = Schemas["CorrectionOut"];
/** Body of POST .../holdings/{row_no}/corrections. Decimals are strings; weight is a fraction. */
export type CorrectionInput = Schemas["CorrectionInput"];
/** Body of POST .../holdings/{row_no}/resolutions and .../runs/{run_id}/resolutions. */
export type ReviewInput = Schemas["ReviewInput"];

export type HoldingsQuery = {
  runId?: string;
  onlyOk?: boolean;
  status?: RecordStatus;
  /** The records after review: corrections applied, resolved rows ok (status filters on that). */
  effective?: boolean;
};

export type UploadResult = {
  document: DocumentOut;
  /** true: 201, a new document. false: 200, the PDF was already uploaded. */
  created: boolean;
};

export type PdfFile = {
  body: ReadableStream<Uint8Array>;
  filename: string;
};

/**
 * The result of a data call (REQ-09). "not_found" is a backend 404 that a page can show.
 * "error" is a network error, a 5xx, a missing endpoint or a mock limit, with a Turkish message.
 */
export type Result<T> =
  | { ok: true; data: T }
  | { ok: false; reason: "not_found"; message: string }
  | { ok: false; reason: "error"; message: string };

export function ok<T>(data: T): Result<T> {
  return { ok: true, data };
}

export function notFound<T>(message: string): Result<T> {
  return { ok: false, reason: "not_found", message };
}

export function failure<T>(message: string): Result<T> {
  return { ok: false, reason: "error", message };
}
