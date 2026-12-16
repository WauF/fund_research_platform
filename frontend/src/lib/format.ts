// Turkish formats and input parsers (SPEC-0004, REQ-18, REQ-28). Pure functions: the server and
// the browser use them. Decimal strings are formatted as strings, without float arithmetic.

const amountFormat = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percentFormat = new Intl.NumberFormat("tr-TR", {
  style: "percent",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const dateFormat = new Intl.DateTimeFormat("tr-TR", {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  timeZone: "Europe/Istanbul",
});
const dateTimeFormat = new Intl.DateTimeFormat("tr-TR", {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});

type Numeric = string | number | null | undefined;

function asNumeric(value: string | number): Intl.StringNumericLiteral | number {
  return typeof value === "number" ? value : (value.trim() as Intl.StringNumericLiteral);
}

/** "40073740.62" → "40.073.740,62 TL". */
export function formatTL(value: Numeric): string {
  if (value === null || value === undefined || value === "") return "—";
  return `${amountFormat.format(asNumeric(value))} TL`;
}

/** A fraction: "0.1059" or 0.1059 → "%10,59". */
export function formatPercent(value: Numeric): string {
  if (value === null || value === undefined || value === "") return "—";
  return percentFormat.format(asNumeric(value));
}

// Below this a two-decimal percent rounds to "%0,00", which reads as zero.
const SMALLEST_PERCENT = 0.00005;
const precisePercentFormat = new Intl.NumberFormat("tr-TR", { style: "percent", maximumSignificantDigits: 3 });

/**
 * A computed weight (a fraction) for display: like formatPercent, but a tiny value that is not
 * zero reads "< %0,01" instead of "%0,00", and never in exponent form (6.9e-12).
 */
export function formatWeight(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value !== 0 && Math.abs(value) < SMALLEST_PERCENT) return value > 0 ? "< %0,01" : "> -%0,01";
  return percentFormat.format(value);
}

/** The same weight with three significant digits, for a tooltip: 9.81e-6 → "%0,000981". */
export function formatWeightPrecise(value: number): string {
  return precisePercentFormat.format(value);
}

/** "2026-09-28" or an ISO date-time → "28.09.2026". */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) return `${dateOnly[3]}.${dateOnly[2]}.${dateOnly[1]}`;
  const date = new Date(hasZone(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

/** An ISO date-time → "29.11.2026 12:58". A time without a zone is UTC (the backend stores UTC). */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(hasZone(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? value : dateTimeFormat.format(date);
}

function hasZone(value: string): boolean {
  return /([zZ]|[+-]\d{2}:?\d{2})$/.test(value);
}

// --- Decimal strings (REQ-21 gap, REQ-28 input) ---

const SCALE = 6; // NUMERIC(24,6) in the database
const ZERO = BigInt(0);
const BASE = BigInt(10) ** BigInt(SCALE);

/** "40073740.62" → 40073740620000n (value × 10^6). Null if the text is not a decimal. */
export function decimalToScaled(value: string): bigint | null {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return null;
  const [, sign, whole, fraction = ""] = match;
  const digits = (fraction + "0".repeat(SCALE)).slice(0, SCALE);
  const scaled = BigInt(whole) * BASE + BigInt(digits);
  return sign === "-" ? -scaled : scaled;
}

/** 40073740620000n → "40073740.62". */
export function scaledToDecimal(value: bigint): string {
  const negative = value < ZERO;
  const absolute = negative ? -value : value;
  const whole = absolute / BASE;
  const fraction = (absolute % BASE).toString().padStart(SCALE, "0").replace(/0+$/, "");
  return `${negative ? "-" : ""}${whole}${fraction ? `.${fraction}` : ""}`;
}

/** Remove extra zeros: "0010.5000" → "10.5", "-0.0" → "0". */
function normalizeDecimal(sign: string, whole: string, fraction: string): string {
  const cleanWhole = whole.replace(/^0+(?=\d)/, "") || "0";
  const cleanFraction = fraction.replace(/0+$/, "");
  const text = cleanFraction ? `${cleanWhole}.${cleanFraction}` : cleanWhole;
  return sign === "-" && /[1-9]/.test(text) ? `-${text}` : text;
}

export type ParseResult = { ok: true; value: string } | { ok: false; error: string };

/**
 * A percent in Turkish format → a fraction string: "10,59" → "0.1059", "%-2,5" → "-0.025".
 * The weight must be in −100 … 100 (a fraction in −1 … 1).
 */
export function parsePercentInput(input: string): ParseResult {
  const text = input.replace(/\s|%/g, "");
  const match = /^([-+]?)(\d+)(?:,(\d+))?$/.exec(text);
  if (!match) return { ok: false, error: "Yüzdeyi Türkçe biçimde yazın, örneğin 10,59." };
  const [, sign, whole, fraction = ""] = match;
  if (fraction.length > 8) return { ok: false, error: "En fazla 8 ondalık hane yazın." };
  // Divide by 100: move the decimal point two places to the left.
  const padded = whole.padStart(3, "0");
  const fractionValue = normalizeDecimal(sign, padded.slice(0, -2), padded.slice(-2) + fraction);
  const scaled = decimalToScaled(fractionValue.replace("-", ""));
  if (scaled === null || scaled > BASE) {
    return { ok: false, error: "Ağırlık -100 ile 100 arasında olmalı." };
  }
  return { ok: true, value: fractionValue };
}

/** A TL amount in Turkish format → a decimal string: "40.073.740,62" → "40073740.62". */
export function parseAmountInput(input: string): ParseResult {
  const text = input.replace(/\s|TL$/gi, "");
  const match = /^([-+]?)(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?$/.exec(text);
  if (!match) return { ok: false, error: "Tutarı Türkçe biçimde yazın, örneğin 40.073.740,62." };
  const [, sign, whole, fraction = ""] = match;
  if (fraction.length > SCALE) return { ok: false, error: `En fazla ${SCALE} ondalık hane yazın.` };
  return { ok: true, value: normalizeDecimal(sign, whole.replace(/\./g, ""), fraction) };
}

export function parseIsinInput(input: string): ParseResult {
  const value = input.trim().toUpperCase();
  if (!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(value)) {
    return { ok: false, error: "ISIN 12 karakter olmalı: 2 harf, 9 harf/rakam, 1 rakam (örneğin TRYAKPO00625)." };
  }
  if (!isinCheckDigitOk(value)) {
    // OCR swaps T/1 and O/0; a mistyped correction must not bring the same error back.
    return { ok: false, error: `${value} ISIN kontrol hanesinden geçmiyor; PDF'teki kodu harf harf kontrol edin.` };
  }
  return { ok: true, value };
}

/** ISO 6166 check digit: letters become 10–35, then the Luhn check over all digits. */
export function isinCheckDigitOk(isin: string): boolean {
  const digits = [...isin].map((char) => (/[A-Z]/.test(char) ? String(char.charCodeAt(0) - 55) : char)).join("");
  let sum = 0;
  for (let i = 0; i < digits.length; i++) {
    let d = Number(digits[digits.length - 1 - i]);
    if (i % 2 === 1) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    sum += d;
  }
  return sum % 10 === 0;
}

export function parseFundCodeInput(input: string): ParseResult {
  const value = input.trim().toUpperCase();
  if (!/^[A-Z0-9]{2,6}$/.test(value)) {
    return { ok: false, error: "Fon kodu 2–6 harf veya rakam olmalı (örneğin BGP)." };
  }
  return { ok: true, value };
}
