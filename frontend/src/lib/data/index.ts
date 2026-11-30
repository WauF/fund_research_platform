// The data functions that pages use (SPEC-0004, REQ-06, REQ-07). Each function selects the
// backend (api.ts) or the mock (mock.ts) from its feature, at request time. A page does not
// know which implementation it gets (REQ-08).
import * as api from "./api";
import { getConfig, usesMock, type Feature } from "./config";
import * as mock from "./mock";
import {
  notFound,
  type Correction,
  type CorrectionInput,
  type DocumentOut,
  type DocumentPage,
  type ExposureResponse,
  type Holding,
  type HoldingsOut,
  type HoldingsQuery,
  type PdfFile,
  type Result,
  type RunOut,
  type UploadResult,
} from "./types";

export { ConfigError, FEATURES, type Feature } from "./config";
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

// --- corrections (provisional, REQ-11) ---

export async function listCorrections(documentId: number, runId: string): Promise<Result<Correction[]>> {
  return (await source("corrections")).listCorrections(documentId, runId);
}

function fieldValue(row: Holding, field: CorrectionInput["field"]): string | null {
  return row[field] ?? null;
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

// --- exposure (provisional, REQ-12) ---

export async function getExposure(
  fundCode: string,
  options: { includeGraph: boolean; compareWith?: string } = { includeGraph: false },
): Promise<Result<ExposureResponse>> {
  return (await source("exposure")).getExposure(fundCode, options);
}
