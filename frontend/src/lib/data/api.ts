// Backend implementation of the data layer (SPEC-0004, REQ-06). Only the Next.js server runs
// this code: the backend has no CORS and the browser must not call API_URL (REQ-38).
import { getConfig } from "./config";
import {
  failure,
  notFound,
  ok,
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
  type HoldingsOut,
  type HoldingsQuery,
  type PdfFile,
  type Result,
  type ReviewInput,
  type RunOut,
  type UploadResult,
} from "./types";

type Call =
  | { ok: true; response: Response }
  | { ok: false; reason: "not_found" | "error"; message: string };

async function readDetail(response: Response): Promise<string | null> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (body.detail !== undefined) return JSON.stringify(body.detail);
  } catch {
    // Not JSON.
  }
  return null;
}

async function call(path: string, init?: RequestInit): Promise<Call> {
  const { apiUrl } = await getConfig();
  let response: Response;
  try {
    response = await fetch(`${apiUrl}${path}`, { cache: "no-store", ...init });
  } catch (error) {
    const cause = error instanceof Error ? error.message : String(error);
    return {
      ok: false,
      reason: "error",
      message: `Backend'e bağlanılamadı (${cause}). API sunucusunun çalıştığını kontrol edin.`,
    };
  }
  if (response.ok) return { ok: true, response };

  const detail = await readDetail(response);
  if (response.status === 404) {
    // FastAPI answers an unknown route with exactly "Not Found". A missing resource has its own text.
    if (detail === "Not Found") {
      return {
        ok: false,
        reason: "error",
        message: `Backend bu uç noktayı henüz sunmuyor: ${init?.method ?? "GET"} ${path.split("?")[0]}.`,
      };
    }
    return { ok: false, reason: "not_found", message: detail ?? "Kayıt bulunamadı." };
  }
  if (response.status === 405) {
    return {
      ok: false,
      reason: "error",
      message: `Backend bu uç noktayı henüz sunmuyor: ${init?.method ?? "GET"} ${path.split("?")[0]}.`,
    };
  }
  const suffix = detail ? `: ${detail}` : ".";
  if (response.status >= 500) {
    return { ok: false, reason: "error", message: `Backend hata verdi (HTTP ${response.status})${suffix}` };
  }
  return { ok: false, reason: "error", message: `İstek reddedildi (HTTP ${response.status})${suffix}` };
}

async function json<T>(path: string, init?: RequestInit): Promise<Result<T>> {
  const result = await call(path, init);
  if (!result.ok) {
    return result.reason === "not_found" ? notFound(result.message) : failure(result.message);
  }
  try {
    return ok((await result.response.json()) as T);
  } catch {
    return failure("Backend'den okunamayan bir cevap geldi.");
  }
}

export function listDocuments(limit: number, offset: number): Promise<Result<DocumentPage>> {
  return json(`/documents?limit=${limit}&offset=${offset}`);
}

export function getDocument(id: number): Promise<Result<DocumentOut>> {
  return json(`/documents/${id}`);
}

export function listRuns(documentId: number): Promise<Result<RunOut[]>> {
  return json(`/documents/${documentId}/runs`);
}

export async function uploadDocument(file: File): Promise<Result<UploadResult>> {
  const body = new FormData();
  body.append("file", file, file.name);
  const result = await call("/documents", { method: "POST", body });
  if (!result.ok) {
    return result.reason === "not_found" ? notFound(result.message) : failure(result.message);
  }
  const document = (await result.response.json()) as DocumentOut;
  return ok({ document, created: result.response.status === 201 });
}

export function getHoldings(documentId: number, query: HoldingsQuery): Promise<Result<HoldingsOut>> {
  const params = new URLSearchParams();
  if (query.runId) params.set("run_id", query.runId);
  if (query.onlyOk) params.set("only_ok", "true");
  if (query.status) params.set("status", query.status);
  if (query.effective) params.set("effective", "true");
  const search = params.size > 0 ? `?${params}` : "";
  return json(`/documents/${documentId}/holdings${search}`);
}

export async function getPdf(documentId: number): Promise<Result<PdfFile>> {
  const result = await call(`/documents/${documentId}/pdf`);
  if (!result.ok) {
    return result.reason === "not_found" ? notFound(result.message) : failure(result.message);
  }
  if (!result.response.body) return failure("Backend boş bir PDF cevabı verdi.");
  return ok({ body: result.response.body, filename: `document-${documentId}.pdf` });
}

export function listCorrections(documentId: number, runId: string): Promise<Result<Correction[]>> {
  return json(`/documents/${documentId}/runs/${encodeURIComponent(runId)}/corrections`);
}

export function saveCorrection(
  documentId: number,
  runId: string,
  rowNo: number,
  input: CorrectionInput,
): Promise<Result<Correction>> {
  return json(`/documents/${documentId}/runs/${encodeURIComponent(runId)}/holdings/${rowNo}/corrections`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

/** Mark a row's issues (rowNo null: the report's) as reviewed, changing no value. */
export function saveResolution(
  documentId: number,
  runId: string,
  rowNo: number | null,
  input: ReviewInput,
): Promise<Result<Correction>> {
  const run = `/documents/${documentId}/runs/${encodeURIComponent(runId)}`;
  return json(rowNo === null ? `${run}/resolutions` : `${run}/holdings/${rowNo}/resolutions`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function getExposure(fundCode: string, options: ExposureOptions): Promise<Result<ExposureResponse>> {
  const params = new URLSearchParams({ include_graph: String(options.includeGraph) });
  if (options.compareWith) params.set("compare_with", options.compareWith);
  if (options.asOf) params.set("as_of", options.asOf);
  return json(`/funds/${encodeURIComponent(fundCode)}/exposure?${params}`);
}

export function getFundPeriods(fundCode: string): Promise<Result<FundPeriods>> {
  return json(`/funds/${encodeURIComponent(fundCode)}/periods`);
}

export function saveSnapshot(fundCode: string, input: SnapshotInput): Promise<Result<Snapshot>> {
  return json(`/funds/${encodeURIComponent(fundCode)}/snapshots`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function listSnapshots(fundCode: string): Promise<Result<SnapshotSummary[]>> {
  return json(`/funds/${encodeURIComponent(fundCode)}/snapshots`);
}

export function getSnapshot(fundCode: string, snapshotId: string): Promise<Result<Snapshot>> {
  return json(`/funds/${encodeURIComponent(fundCode)}/snapshots/${encodeURIComponent(snapshotId)}`);
}
