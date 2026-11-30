// Correction helpers that the server and the browser share (SPEC-0004, REQ-27, REQ-28).
import type { Correction, CorrectionField } from "@/lib/data/types";
import { ASSET_TYPES } from "@/lib/labels";
import {
  formatPercent,
  formatTL,
  parseAmountInput,
  parseFundCodeInput,
  parseIsinInput,
  parsePercentInput,
  type ParseResult,
} from "@/lib/format";
import { assetTypeLabel } from "@/lib/labels";

/** Convert the text of the form to the API value: weight "10,59" → "0.1059", value "40.073.740,62" → "40073740.62". */
export function validateCorrectionValue(field: CorrectionField, input: string): ParseResult {
  if (input.trim() === "") return { ok: false, error: "Yeni değeri yazın." };
  switch (field) {
    case "weight":
      return parsePercentInput(input);
    case "value":
      return parseAmountInput(input);
    case "isin":
      return parseIsinInput(input);
    case "held_fund_code":
      return parseFundCodeInput(input);
    case "asset_type":
      return (ASSET_TYPES as readonly string[]).includes(input)
        ? { ok: true, value: input }
        : { ok: false, error: "Listeden bir varlık türü seçin." };
  }
}

/** Show an API value of a field in Turkish format. */
export function formatFieldValue(field: CorrectionField, value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  switch (field) {
    case "weight":
      return formatPercent(value);
    case "value":
      return formatTL(value);
    case "asset_type":
      return assetTypeLabel(value);
    default:
      return value;
  }
}

/** The latest correction of each (row, field). Resolutions change no field and are left out. */
export function latestCorrections(corrections: Correction[]): Map<number, Partial<Record<CorrectionField, Correction>>> {
  const byRow = new Map<number, Partial<Record<CorrectionField, Correction>>>();
  for (const correction of [...corrections].sort((a, b) => a.id - b.id)) {
    const { row_no: rowNo, field } = correction;
    if (rowNo === null || field === null) continue;
    const fields = byRow.get(rowNo) ?? {};
    fields[field] = correction;
    byRow.set(rowNo, fields);
  }
  return byRow;
}

/**
 * Whether a reviewer already decided on this row (any correction or resolution) or, with rowNo
 * null, resolved the report as a whole. The backend uses the same rule for the effective status.
 */
export function isReviewed(corrections: Correction[], rowNo: number | null): boolean {
  return corrections.some((item) => item.row_no === rowNo);
}

/** What a weight is measured against: the row's own basis, in words a reviewer can check. */
export function weightBasisText(basis: string): string {
  switch (basis) {
    case "total":
      return "FTD: fonun toplam değerine göre";
    case "portfolio":
      return "FPD: fon portföy değerine göre";
    default:
      return "tabanı bilinmiyor";
  }
}

/**
 * A weight typed from the PDF's FPD column into a row stored on FTD (#44 review): the most
 * visible percentage on the standard template is the FPD one, and look-through would use it as
 * if it were FTD. Returns the two weights as fractions when the input matches the FPD weight
 * (value / portfolio value) and not the FTD one (value / total value), else null.
 */
export function fpdSlip(
  input: string,
  value: string,
  portfolioValue: string | null | undefined,
  totalValue: string | null | undefined,
): { fpd: number; ftd: number } | null {
  const typed = Number(input);
  const fpd = Number(value) / Number(portfolioValue);
  const ftd = Number(value) / Number(totalValue);
  if (![typed, fpd, ftd].every(Number.isFinite)) return null;
  // Half a unit in the last place of a two-decimal percentage: 0,005 % = 0.00005.
  const near = (a: number, b: number) => Math.abs(a - b) < 0.00005;
  return near(typed, fpd) && !near(typed, ftd) ? { fpd, ftd } : null;
}
