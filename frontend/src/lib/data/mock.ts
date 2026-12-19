// Mock implementation of the data layer (SPEC-0004, REQ-06, REQ-15, REQ-16). The data are
// copies of docs/specs/0004-assets/ (real API responses). They give the same results as the
// backend for the same request.
import { readFile } from "node:fs/promises";
import path from "node:path";

import documentsJson from "@/lib/mock/data/documents.json";
import exposureFaJson from "@/lib/mock/data/exposure-FA.json";
import exposureIrfJson from "@/lib/mock/data/exposure-IRF.json";
import holdings1Json from "@/lib/mock/data/holdings-1.json";
import holdings2Json from "@/lib/mock/data/holdings-2.json";
import runs1Json from "@/lib/mock/data/runs-1.json";
import runs2Json from "@/lib/mock/data/runs-2.json";

import {
  failure,
  notFound,
  ok,
  type Correction,
  type CorrectionInput,
  type DocumentOut,
  type DocumentPage,
  type ExposureResponse,
  type HoldingsOut,
  type HoldingsQuery,
  type PdfFile,
  type ResearchJob,
  type ResearchStep,
  type Result,
  type ReviewInput,
  type RunOut,
  type UploadResult,
} from "./types";

const documents = (documentsJson as DocumentPage).items;
const runsByDocument: Record<number, RunOut[]> = {
  1: runs1Json as RunOut[],
  2: runs2Json as RunOut[],
};
/** One holdings file per run: the response of GET /documents/{id}/holdings?run_id=<run>. */
const holdingsByRun: Record<string, HoldingsOut> = Object.fromEntries(
  [holdings1Json as HoldingsOut, holdings2Json as HoldingsOut].map((item) => [item.run.id, item]),
);
function hhi(weights: number[]): number {
  const total = weights.reduce((sum, weight) => sum + Math.abs(weight), 0);
  return total === 0
    ? 0
    : weights.reduce((sum, weight) => sum + (Math.abs(weight) / total) ** 2, 0);
}

function exposureMock(value: unknown): ExposureResponse {
  const exposure = value as Omit<ExposureResponse, "analytics" | "overlap">;
  const direct = exposure.graph?.edges
    .filter((edge) => edge.source === `FUND:${exposure.root_fund}`)
    .map((edge) => edge.weight) ?? [];
  const directHhi = hhi(direct);
  const lookthroughHhi = hhi(exposure.exposures.map((row) => row.weight));
  return {
    ...exposure,
    params: { ...exposure.params, compare_with: null },
    analytics: {
      method_comparison: {
        matches: true,
        tolerance: 1e-9,
        max_abs_difference: 0,
        recursive_total: exposure.total,
        matrix_total: exposure.total,
      },
      hhi: {
        direct: directHhi,
        lookthrough: lookthroughHhi,
        change: lookthroughHhi - directHhi,
      },
    },
    overlap: null,
  };
}

const exposures: Record<string, ExposureResponse> = {
  FA: exposureMock(exposureFaJson),
  IRF: exposureMock(exposureIrfJson),
};

function newestFirst<T extends { created_at: string }>(items: T[]): T[] {
  return [...items].sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export async function listDocuments(limit: number, offset: number): Promise<Result<DocumentPage>> {
  const sorted = [...documents].sort(
    (a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id,
  );
  return ok({ items: sorted.slice(offset, offset + limit), total: sorted.length, limit, offset });
}

export async function getDocument(id: number): Promise<Result<DocumentOut>> {
  const document = documents.find((item) => item.id === id);
  return document ? ok(document) : notFound(`document ${id} not found`);
}

export async function listRuns(documentId: number): Promise<Result<RunOut[]>> {
  if (!documents.some((item) => item.id === documentId)) {
    return notFound(`document ${documentId} not found`);
  }
  return ok(newestFirst(runsByDocument[documentId] ?? []));
}

export async function uploadDocument(file: File): Promise<Result<UploadResult>> {
  void file;
  return failure(
    "Mock modunda PDF yüklenemez: yükleme için DATA_SOURCE=api gerekli (MOCK_FEATURES içinde documents olmamalı).",
  );
}

export async function getHoldings(documentId: number, query: HoldingsQuery): Promise<Result<HoldingsOut>> {
  if (!documents.some((item) => item.id === documentId)) {
    return notFound(`document ${documentId} not found`);
  }
  const runs = newestFirst(runsByDocument[documentId] ?? []);

  let run: RunOut | undefined;
  if (query.runId) {
    run = runs.find((item) => item.id === query.runId);
    if (!run) return notFound(`run ${query.runId} not found for document ${documentId}`);
  } else {
    run = query.onlyOk ? runs.find((item) => item.status === "ok") : runs[0];
    if (!run) {
      const detail = "no extraction run" + (query.onlyOk ? " that passed validation" : "");
      return notFound(`${detail} for document ${documentId}`);
    }
  }

  const data = holdingsByRun[run.id];
  if (!data) return notFound(`run ${run.id} not found for document ${documentId}`);
  const holdings = query.status
    ? data.holdings.filter((item) => item.status === query.status)
    : data.holdings;
  // run.holding_count stays the count of all rows of the run.
  return ok({ run: data.run, summary: data.summary, holdings });
}

/** Read <MOCK_PDF_DIR>/<CODE>/<original_filename>; CODE is the text before the first "_". */
export async function readPdf(document: DocumentOut, mockPdfDir: string): Promise<Result<PdfFile>> {
  const filename = path.basename(document.original_filename);
  const code = filename.split("_")[0];
  if (!filename.includes("_") || !/^[A-Z0-9]{2,6}$/.test(code)) {
    return notFound(`Dosya adından fon kodu okunamadı: "${document.original_filename}".`);
  }
  const relative = path.join(mockPdfDir, code, filename);
  try {
    // MOCK_PDF_DIR is a runtime folder outside the app: do not trace it into the build output.
    const bytes = await readFile(path.resolve(/*turbopackIgnore: true*/ process.cwd(), relative));
    return ok({ body: new Blob([new Uint8Array(bytes)]).stream(), filename });
  } catch {
    return notFound(`Dosya bulunamadı: ${relative} (MOCK_PDF_DIR=${mockPdfDir}).`);
  }
}

// --- Corrections: in memory on the server (REQ-11). They disappear when the server restarts. ---
// The mock keeps corrections and resolutions but does not compute the effective status: runs and
// rows keep the status of the copied responses.

type CorrectionStore = { nextId: number; byRun: Map<string, Correction[]> };

const store: CorrectionStore = ((globalThis as { __mockCorrections?: CorrectionStore }).__mockCorrections ??= {
  nextId: 1,
  byRun: new Map(),
});

function storeKey(documentId: number, runId: string): string {
  return `${documentId}:${runId}`;
}

export async function listCorrections(documentId: number, runId: string): Promise<Result<Correction[]>> {
  return ok([...(store.byRun.get(storeKey(documentId, runId)) ?? [])]);
}

/** The caller (index.ts) checks that the row exists and gives the old value. */
export async function saveCorrection(
  documentId: number,
  runId: string,
  rowNo: number,
  input: CorrectionInput,
  oldValue: string | null,
): Promise<Result<Correction>> {
  return ok(
    add(documentId, runId, {
      row_no: rowNo,
      field: input.field,
      old_value: oldValue,
      new_value: input.value,
      note: input.note,
      created_by: input.created_by,
    }),
  );
}

/** The caller (index.ts) checks that the row or the report has an issue to resolve. */
export async function saveResolution(
  documentId: number,
  runId: string,
  rowNo: number | null,
  input: ReviewInput,
): Promise<Result<Correction>> {
  const decision = { row_no: rowNo, field: null, old_value: null, new_value: null, ...input };
  return ok(add(documentId, runId, decision));
}

function add(documentId: number, runId: string, decision: Omit<Correction, "id" | "created_at">): Correction {
  const correction: Correction = { id: store.nextId++, ...decision, created_at: new Date().toISOString() };
  const key = storeKey(documentId, runId);
  store.byRun.set(key, [...(store.byRun.get(key) ?? []), correction]);
  return correction;
}

export async function getExposure(
  fundCode: string,
  options: { includeGraph: boolean; compareWith?: string },
): Promise<Result<ExposureResponse>> {
  const exposure = exposures[fundCode];
  if (!exposure) return notFound(`no exposure for fund ${fundCode}`);
  return ok(options.includeGraph ? exposure : { ...exposure, graph: null });
}

// --- research (#89): a finished job at once, built from the exposure mock ---

const researchJobs: ResearchJob[] = [];

function mockSteps(fundCode: string): { referenceDate: string | null; steps: ResearchStep[] } {
  const exposure = exposures[fundCode];
  if (!exposure) {
    const none: ResearchStep = {
      fund_code: fundCode, weight: 1, outcome: "no_report", detail: "mock verisinde bu fon yok",
      period_end: null, published_at: null, kap_url: null, document_id: null,
      extraction_run_id: null, new: false,
    };
    return { referenceDate: null, steps: [none] };
  }
  const direct = new Map(
    (exposure.graph?.edges ?? [])
      .filter((edge) => edge.source === `FUND:${fundCode}`)
      .map((edge) => [edge.target.replace(/^FUND:/, ""), edge.weight]),
  );
  const opened: ResearchStep[] = exposure.inputs
    .filter((input) => input.period_end)
    .map((input) => ({
      fund_code: input.fund_code,
      weight: input.fund_code === fundCode ? 1 : Math.abs(direct.get(input.fund_code) ?? 0),
      outcome: "ok",
      detail: "",
      period_end: input.period_end,
      published_at: null,
      kap_url: null,
      document_id: input.document_id,
      extraction_run_id: input.extraction_run_id,
      new: false,
    }));
  const missing: ResearchStep[] = exposure.unresolved
    .filter((fund) => fund.reason === "no_report")
    .map((fund) => ({
      fund_code: fund.fund_code, weight: Math.abs(fund.weight), outcome: "no_report",
      detail: "mock: raporu yok", period_end: null, published_at: null, kap_url: null,
      document_id: null, extraction_run_id: null, new: false,
    }));
  return { referenceDate: exposure.reference_date, steps: [...opened, ...missing] };
}

export async function startResearch(fundCode: string, asOf?: string): Promise<Result<ResearchJob>> {
  const now = new Date().toISOString();
  const { referenceDate, steps } = mockSteps(fundCode);
  const job: ResearchJob = {
    id: researchJobs.length + 1,
    fund_code: fundCode,
    as_of: asOf ?? null,
    state: "done",
    created_at: now,
    started_at: now,
    finished_at: now,
    error: null,
    progress: steps.map((step) => ({ fund_code: step.fund_code, stage: "listing", at: now })),
    result: { reference_date: referenceDate, steps, below_cutoff: {}, refused: null, requests: 0 },
  };
  researchJobs.push(job);
  return ok(job);
}

export async function getResearch(jobId: number): Promise<Result<ResearchJob>> {
  const job = researchJobs.find((item) => item.id === jobId);
  return job ? ok(job) : notFound(`research ${jobId} not found`);
}

export async function listResearch(fundCode?: string, limit = 10): Promise<Result<ResearchJob[]>> {
  const jobs = researchJobs.filter((job) => !fundCode || job.fund_code === fundCode);
  return ok(jobs.slice(-limit).reverse());
}
