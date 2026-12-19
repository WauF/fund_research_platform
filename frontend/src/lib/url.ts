// Small helpers for URL search parameters.
export type SearchParams = { [key: string]: string | string[] | undefined };

export function firstParam(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/** Build "?a=1&b=2" from values; undefined and empty values are left out. */
export function query(values: Record<string, string | number | undefined | null>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** as_of value that asks for the newest report, also when DEFAULT_AS_OF pins another date (#92). */
export const LATEST_AS_OF = "latest";
