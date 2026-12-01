// Validation issues in plain Turkish. The backend writes one English sentence per issue with raw
// numbers (backend/extraction/validation.py); here each known code gets a short title and one line
// with the numbers in Turkish format. An unknown code or message shape keeps the backend's text.
import type { IssueOut } from "@/lib/data/types";
import { decimalToScaled, formatPercent, formatTL, scaledToDecimal } from "@/lib/format";

export type IssueText = { title: string; detail?: string };

const BASIS: Record<string, string> = { portfolio: "FPD", total: "FTD" };
const basis = (value: string) => BASIS[value] ?? value;

const TITLES: Record<string, string> = {
  holdings_value_mismatch: "Satırların toplamı portföy değerini tutmuyor",
  summary_components_mismatch: "Özet tablo kalemleri toplamı tutmuyor",
  weights_mismatch: "Ağırlıkların toplamı tutmuyor",
  summary_missing: "Fon toplam değer tablosu bulunamadı",
  summary_quote_not_found: "Özet tablonun alıntısı PDF'te yok",
  weight_basis_unknown: "Ağırlık tabanı belirlenemedi",
  baseline_warning: "Çıkarım uyarısı",
  extraction_error: "Çıkarım hatası",
  page_out_of_range: "Sayfa numarası geçersiz",
  quote_not_found: "Alıntı PDF sayfasında yok",
  value_not_in_quote: "Değer alıntıda yazmıyor",
  fund_code_not_in_quote: "Fon kodu alıntıda yazmıyor",
  fund_code_missing: "Fon kodu eksik",
  isin_check_digit: "ISIN kontrol basamağı hatalı",
  isin_unknown: "Bilinmeyen ISIN",
  weight_value_mismatch: "Ağırlık, değerle tutmuyor",
};

/** "44347999365.45" − "45335083717.89" as a TL amount without the sign: "987.084.352,44 TL". */
function tlDifference(a: string, b: string): string | null {
  const left = decimalToScaled(a);
  const right = decimalToScaled(b);
  if (left === null || right === null) return null;
  const gap = left - right;
  return formatTL(scaledToDecimal(gap < BigInt(0) ? -gap : gap));
}

/** The backend's percent text "2,18" or "0.0131" → "%2,18". */
const percentFromText = (text: string) => formatPercent(Number(text.replace(",", ".")) / 100);

function weightHint(hint: string): string {
  let match = /^([\d,.-]+) is not one of the row's printed percentages/.exec(hint);
  if (match) return `%${match[1]} satırda basılı değil: yanlış okunmuş.`;
  match = /^The printed ([\d,.-]+) is value \/ (\w+) value/.exec(hint);
  if (match) return `Basılı ${percentFromText(match[1])} = değer / ${basis(match[2])}: satırın diğer ağırlığı tutuyor.`;
  match = /^([\d,.-]+)% is (\S+) \/ (\w+) value/.exec(hint);
  if (match) return `${percentFromText(match[1])} = ${match[2]} / ${basis(match[3])} (satırdaki başka bir sayı).`;
  return hint;
}

/** The reasons backend/extraction/llm.py gives for a row it could not convert. */
function extractionReason(reason: string): string {
  let match = /^weight: input should be less than or equal to 1 \(read ([\d.,-]+)\)/.exec(reason);
  if (match) return `ağırlık %100'ün üstünde okundu (${formatPercent(Number(match[1]))}).`;
  if (/^weight not given and cannot be derived on the unknown basis/.test(reason)) {
    return "ağırlık yok ve taban bilinmediği için hesaplanamıyor.";
  }
  match = /^no weight, derived ([\d.-]+)/.exec(reason);
  if (match) return `ağırlık yoktu, ${formatPercent(match[1])} hesaplandı.`;
  return reason;
}

function detail(code: string, message: string): string | undefined {
  let m: RegExpExecArray | null;
  switch (code) {
    case "holdings_value_mismatch":
      if ((m = /^rows sum to (\S+), portfolio value is (\S+) \(([\d.]+)% apart\)/.exec(message))) {
        const gap = tlDifference(m[1], m[2]);
        return `Satırlar ${formatTL(m[1])}, FPD ${formatTL(m[2])}. Fark ${gap ?? "—"} (${formatPercent(Number(m[3]) / 100)}).`;
      }
      break;
    case "summary_components_mismatch":
      if ((m = /differ from total by (\S+)/.exec(message))) return `Fark ${formatTL(m[1].replace(/^-/, ""))}.`;
      break;
    case "weights_mismatch":
      if ((m = /^(\w+) weights sum to ([\d.-]+), expected ([\d.-]+)/.exec(message))) {
        return `${basis(m[1])} ağırlıkları ${formatPercent(m[2])}, beklenen ${formatPercent(m[3])}.`;
      }
      break;
    case "summary_missing":
      return "Toplamlar kontrol edilemedi.";
    case "summary_quote_not_found":
      return "";
    case "weight_basis_unknown":
      return "Ağırlıklar FTD'ye çevrilemedi.";
    case "extraction_error":
      if ((m = /^row (\d+) \((['"])(.*)\2\)(?: not converted)?: (.*)$/.exec(message))) {
        return `Satır ${m[1]} (${m[3].trim()}): ${extractionReason(m[4])}`;
      }
      return message;
    case "baseline_warning":
      return message;
    case "page_out_of_range":
      if ((m = /^page (\d+) does not exist \(document has (\d+)\)/.exec(message))) {
        return `Sayfa ${m[1]} istendi, doküman ${m[2]} sayfa.`;
      }
      break;
    case "quote_not_found":
      if ((m = /on page (\d+)/.exec(message))) return `Sayfa ${m[1]}.`;
      break;
    case "value_not_in_quote":
      if ((m = /^value (\S+) is not printed/.exec(message))) return formatTL(m[1]);
      break;
    case "fund_code_not_in_quote":
      if ((m = /^(\S+) does not appear/.exec(message))) return m[1];
      break;
    case "fund_code_missing":
      return "Fon satırında fon kodu yok: look-through burada durur.";
    case "isin_check_digit":
      if ((m = /^(\S+) fails/.exec(message))) return m[1];
      break;
    case "isin_unknown":
      if ((m = /^(\S+) is not a known ISIN(?:; did you mean (\S+)\?)?/.exec(message))) {
        return m[2] ? `${m[1]}. Olası doğru ISIN: ${m[2]}.` : m[1];
      }
      break;
    case "weight_value_mismatch":
      if ((m = /^weight ([\d.-]+), but value \/ (\w+) value is ([\d.-]+)(?:\. (.*))?$/.exec(message))) {
        const line = `Okunan ${formatPercent(m[1])}, değer / ${basis(m[2])} = ${formatPercent(m[3])}.`;
        return m[4] ? `${line} ${weightHint(m[4])}` : line;
      }
      break;
  }
  return undefined;
}

export function describeIssue(issue: IssueOut): IssueText {
  const title = TITLES[issue.code];
  if (!title) return { title: issue.message };
  // A known code with a message this file can't read: the backend's sentence is still the detail.
  // "" means the title says it all.
  const text = detail(issue.code, issue.message);
  return { title, detail: text === undefined ? issue.message : text || undefined };
}
