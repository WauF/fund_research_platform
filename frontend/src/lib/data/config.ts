// Data source configuration (SPEC-0004, REQ-01 to REQ-03).
// The variables are read on the server at request time, never at build time and never in the
// browser (no NEXT_PUBLIC_ prefix).
import { connection } from "next/server";

export const FEATURES = ["documents", "holdings", "pdf", "corrections", "exposure"] as const;
export type Feature = (typeof FEATURES)[number];

export const DATA_SOURCES = ["mock", "api"] as const;
export type DataSource = (typeof DATA_SOURCES)[number];

export type DataConfig = {
  dataSource: DataSource;
  /** Features that use mock data, in the order of FEATURES. */
  mockFeatures: Feature[];
  apiUrl: string;
  mockPdfDir: string;
  /** DEFAULT_AS_OF: the exposure screen opens on this date unless the URL names one (#92). */
  defaultAsOf: string | null;
};

/** A wrong environment variable. The message names the variable and the value. */
export class ConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConfigError";
  }
}

function isFeature(value: string): value is Feature {
  return (FEATURES as readonly string[]).includes(value);
}

function isDataSource(value: string): value is DataSource {
  return (DATA_SOURCES as readonly string[]).includes(value);
}

/** A real calendar date written as YYYY-MM-DD. */
export function isIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value);
}

/** Parse the variables. Pure: tests and callers give the environment. */
export function parseConfig(env: Record<string, string | undefined>): DataConfig {
  const rawSource = (env.DATA_SOURCE ?? "").trim();
  const dataSource = rawSource === "" ? "mock" : rawSource;
  if (!isDataSource(dataSource)) {
    throw new ConfigError(
      `Geçersiz ortam değişkeni: DATA_SOURCE="${rawSource}". Geçerli değerler: ${DATA_SOURCES.join(", ")}.`,
    );
  }

  const listed = (env.MOCK_FEATURES ?? "")
    .split(",")
    .map((item) => item.trim())
    .filter((item) => item !== "");
  for (const item of listed) {
    if (!isFeature(item)) {
      throw new ConfigError(
        `Geçersiz ortam değişkeni: MOCK_FEATURES içinde "${item}" var. Geçerli değerler: ${FEATURES.join(", ")}.`,
      );
    }
  }

  const mockFeatures =
    dataSource === "mock" ? [...FEATURES] : FEATURES.filter((feature) => listed.includes(feature));

  const apiUrl = (env.API_URL ?? "").trim() || "http://localhost:8000";
  const mockPdfDir = (env.MOCK_PDF_DIR ?? "").trim() || "../data/raw";

  const rawAsOf = (env.DEFAULT_AS_OF ?? "").trim();
  if (rawAsOf && !isIsoDate(rawAsOf)) {
    throw new ConfigError(
      `Geçersiz ortam değişkeni: DEFAULT_AS_OF="${rawAsOf}". Tarih YYYY-AA-GG biçiminde olmalı (örneğin 2026-09-30).`,
    );
  }

  return {
    dataSource,
    mockFeatures,
    apiUrl: apiUrl.replace(/\/+$/, ""),
    mockPdfDir,
    defaultAsOf: rawAsOf || null,
  };
}

/** Read the configuration of this request. Throws ConfigError for a wrong value. */
export async function getConfig(): Promise<DataConfig> {
  // Request-time read: prerendering stops here, so one build works with each value.
  await connection();
  return parseConfig(process.env);
}

export async function usesMock(feature: Feature): Promise<boolean> {
  return (await getConfig()).mockFeatures.includes(feature);
}
