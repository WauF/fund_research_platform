// Types that pages use. The same types come from the mock and the backend implementation
// (SPEC-0004, REQ-08). Existing endpoints: generated from the OpenAPI document (REQ-13).
import type { components } from "@/lib/api/schema";

export type * from "@/lib/api/provisional";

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

export type HoldingsQuery = {
  runId?: string;
  onlyOk?: boolean;
  status?: RecordStatus;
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
