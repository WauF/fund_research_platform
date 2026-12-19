// The data functions that pages use (SPEC-0004, REQ-06, REQ-07). Each function selects the
// backend (api.ts) or the mock (mock.ts) from its feature, at request time. A page does not
// know which implementation it gets (REQ-08).
import * as api from "./api";
import { getConfig, usesMock, type Feature } from "./config";
import * as mock from "./mock";
import {
  failure,
  notFound,
  type Correction,
  type CorrectionInput,
  type DocumentOut,
  type DocumentPage,
  type ExposureOptions,
  type ExposureResponse,
  type FundPeriods,
  type Snapshot,
  type SnapshotInput,
  type SnapshotSummary,
  type Holding,
  type HoldingsOut,
  type HoldingsQuery,
  type PdfFile,
  type Result,
  type ReviewInput,
  type RunOut,
  type UploadResult,
} from "./types";

export { ConfigError, FEATURES, isIsoDate, type Feature } from "./config";
export * from "./types";

/** The functions that both implementations give with the same types (REQ-08). */
type Implementation = Pick<
  typeof api,
  | "listDocuments"
  | "getDocument"
  | "listRuns"
  | "uploadDocument"
  | "getHoldings"
  | "listCorrections"
  | "getExposure"
  | "getFundPeriods"
  | "saveSnapshot"
  | "listSnapshots"
  | "getSnapshot"
>;

async function source(feature: Feature): Promise<Implementation> {
  const implementation: Implementation = (await usesMock(feature)) ? mock : api;
  return implementation;
}

/** The features that use mock data now, for the header badge (REQ-05). */
export async function mockedFeatures(): Promise<Feature[]> {
  return (await getConfig()).mockFeatures;
}

// --- documents ---

export async function listDocuments(limit: number, offset: number): Promise<Result<DocumentPage>> {
  return (await source("documents")).listDocuments(limit, offset);
}

export async function getDocument(id: number): Promise<Result<DocumentOut>> {
  return (await source("documents")).getDocument(id);
}

export async function listRuns(documentId: number): Promise<Result<RunOut[]>> {
  return (await source("documents")).listRuns(documentId);
}

export async function uploadDocument(file: File): Promise<Result<UploadResult>> {
  return (await source("documents")).uploadDocument(file);
}

// --- holdings ---

export async function getHoldings(documentId: number, query: HoldingsQuery = {}): Promise<Result<HoldingsOut>> {
  return (await source("holdings")).getHoldings(documentId, query);
}

// --- pdf (REQ-10) ---

export async function getPdf(documentId: number): Promise<Result<PdfFile>> {
  if (!(await usesMock("pdf"))) return api.getPdf(documentId);
  // The mock finds the file from the document, which can come from the backend.
  const document = await getDocument(documentId);
  if (!document.ok) return document;
  return mock.readPdf(document.data, (await getConfig()).mockPdfDir);
}

// --- corrections and resolutions (REQ-11, #33) ---

export async function listCorrections(documentId: number, runId: string): Promise<Result<Correction[]>> {
  return (await source("corrections")).listCorrections(documentId, runId);
}

function fieldValue(row: Holding, field: CorrectionInput["field"]): string | null {
  return row[field] ?? null;
}

/** Mark a row's issues as reviewed, or with rowNo null the report's, without changing a value. */
export async function saveResolution(
  documentId: number,
  runId: string,
  rowNo: number | null,
  input: ReviewInput,
): Promise<Result<Correction>> {
  if (!(await usesMock("corrections"))) return api.saveResolution(documentId, runId, rowNo, input);

  // The mock refuses what the backend refuses: a row that doesn't exist, nothing to resolve.
  const holdings = await getHoldings(documentId, { runId });
  if (!holdings.ok) return holdings;
  const { run } = holdings.data;
  if (rowNo === null) {
    if (!run.issues.some((issue) => issue.row_no === null || issue.row_no === undefined)) {
      return failure("İstek reddedildi (HTTP 409): the report has no report-level issue to resolve");
    }
  } else {
    const row = holdings.data.holdings.find((item) => item.row_no === rowNo);
    if (!row) return notFound(`row ${rowNo} not found in run ${runId}`);
    if (!run.issues.some((issue) => issue.row_no === rowNo) && row.status !== "needs_review") {
      return failure(`İstek reddedildi (HTTP 409): row ${rowNo} has no issue to resolve`);
    }
  }
  return mock.saveResolution(documentId, runId, rowNo, input);
}

export async function saveCorrection(
  documentId: number,
  runId: string,
  rowNo: number,
  input: CorrectionInput,
): Promise<Result<Correction>> {
  if (!(await usesMock("corrections"))) return api.saveCorrection(documentId, runId, rowNo, input);

  // The mock checks the row as the backend will, and keeps the old value of the field.
  const holdings = await getHoldings(documentId, { runId });
  if (!holdings.ok) return holdings;
  const row = holdings.data.holdings.find((item) => item.row_no === rowNo);
  if (!row) return notFound(`row ${rowNo} not found in run ${runId}`);
  const previous = await mock.listCorrections(documentId, runId);
  const last = previous.ok
    ? previous.data.findLast((item) => item.row_no === rowNo && item.field === input.field)
    : undefined;
  const oldValue = last ? last.new_value : fieldValue(row, input.field);
  return mock.saveCorrection(documentId, runId, rowNo, input, oldValue);
}

// --- exposure (REQ-12) ---

export async function getExposure(
  fundCode: string,
  options: ExposureOptions = { includeGraph: false },
): Promise<Result<ExposureResponse>> {
  return (await source("exposure")).getExposure(fundCode, options);
}

/** The periods the exposure screen can open a fund on, newest first (#92). */
export async function getFundPeriods(fundCode: string): Promise<Result<FundPeriods>> {
  return (await source("exposure")).getFundPeriods(fundCode);
}

/** DEFAULT_AS_OF, or null: the exposure screen then opens on the newest report. */
export async function defaultAsOf(): Promise<string | null> {
  return (await getConfig()).defaultAsOf;
}

// --- saved results (#93); they belong to the exposure feature ---

export async function saveSnapshot(fundCode: string, input: SnapshotInput): Promise<Result<Snapshot>> {
  return (await source("exposure")).saveSnapshot(fundCode, input);
}

export async function listSnapshots(fundCode: string): Promise<Result<SnapshotSummary[]>> {
  return (await source("exposure")).listSnapshots(fundCode);
}

export async function getSnapshot(fundCode: string, snapshotId: string): Promise<Result<Snapshot>> {
  return (await source("exposure")).getSnapshot(fundCode, snapshotId);
}
