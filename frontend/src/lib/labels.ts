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

// Research from the screen (#89): each fund's outcome (research.chain.Outcome), and why it isn't
// open on the exposure screen when it isn't.
export const RESEARCH_OUTCOME_LABELS: Record<string, string> = {
  ok: "Açıldı",
  needs_review: "İnceleme bekliyor",
  needs_llm: "LLM gerekli",
  needs_ocr: "OCR gerekli",
  no_report: "KAP'ta rapor yok",
  failed: "Hata",
  not_fetched: "Getirilmedi",
};

export const RESEARCH_OUTCOME_REASONS: Record<string, string> = {
  ok: "Çıkarıldı ve kontroller geçti (ya da incelendi); maruziyette kullanılır.",
  needs_review:
    "Çıkarıldı ama doğrulama bir sorun buldu. İncelenene kadar maruziyette açılmaz (karar 0008); alt fonları yine de getirildi.",
  needs_llm: "Standart şablon değil ve LLM ayarlı değil. LLM ayarlanınca aynı araştırma onu çıkarır.",
  needs_ocr: "Taranmış PDF ve bu makinede Tesseract yok.",
  no_report: "KAP'ta bu tarihe yakın kullanılabilir portföy raporu yok (ya da fon KAP'ta değil).",
  failed: "Beklenmeyen bir hata; ayrıntı yanda. Araştırmayı tekrar başlatmak yeniden dener.",
  not_fetched: "KAP istekleri reddettiği ya da fon sınırı aşıldığı için sırası gelmedi.",
};

export const RESEARCH_STAGE_LABELS: Record<string, string> = {
  listing: "KAP'ta raporları listeliyor",
  downloading: "PDF'i indiriyor",
  extracting: "Çıkarıyor ve doğruluyor",
};

export const JOB_STATE_LABELS: Record<string, string> = {
  queued: "Sırada",
  running: "Çalışıyor",
  done: "Bitti",
  failed: "Başarısız",
};
