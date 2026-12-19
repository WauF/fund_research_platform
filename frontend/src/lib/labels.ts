// Turkish labels of the enum values of the data contract (docs/veri-sozlesmesi.md §3.4).
import type { AssetType, CorrectionField } from "@/lib/data/types";

export const ASSET_TYPES: readonly AssetType[] = [
  "equity",
  "bond",
  "fund",
  "etf",
  "deposit",
  "repo",
  "derivative",
  "cash",
  "other",
];

export const ASSET_TYPE_LABELS: Record<AssetType, string> = {
  equity: "Hisse",
  bond: "Tahvil / bono",
  fund: "Yatırım fonu",
  etf: "Borsa yatırım fonu",
  deposit: "Mevduat",
  repo: "Repo",
  derivative: "Türev (VİOP)",
  cash: "Nakit",
  other: "Diğer",
};

export function assetTypeLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return ASSET_TYPE_LABELS[value as AssetType] ?? value;
}

export const WEIGHT_BASIS_LABELS: Record<string, string> = {
  portfolio: "FPD",
  total: "FTD",
  unknown: "Bilinmiyor",
};

export const REPORT_KIND_LABELS: Record<string, string> = {
  monthly: "Aylık",
  weekly: "Haftalık",
};

export const CORRECTION_FIELDS: readonly CorrectionField[] = [
  "value",
  "weight",
  "isin",
  "held_fund_code",
  "asset_type",
];

export const CORRECTION_FIELD_LABELS: Record<CorrectionField, string> = {
  value: "Değer (TL)",
  weight: "Ağırlık (%)",
  isin: "ISIN",
  held_fund_code: "Fon kodu",
  asset_type: "Varlık türü",
};

export const UNRESOLVED_REASON_LABELS: Record<string, string> = {
  no_report: "Rapor yok",
  below_cutoff: "Eşik altında",
};

// What a reviewer found (#71). Decisions made before it was asked have none.
export const CORRECTION_OUTCOME_LABELS: Record<string, string> = {
  value_fixed: "yanlış okunmuş, düzeltildi",
  pdf_wrong: "PDF'in kendisi yanlış",
  row_missing: "satır eksik, düzeltilemez",
  checked: "kayıt doğru",
};
