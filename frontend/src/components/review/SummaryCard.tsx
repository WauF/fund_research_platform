// Summary card of the report (SPEC-0004, REQ-25). The gap is the only arithmetic on decimal
// strings: A + B + C + D + E − total, exact in units of 10^-6.
import { Notice } from "@/components/Notice";
import type { ReportSummary } from "@/lib/data";
import { decimalToScaled, formatTL, scaledToDecimal } from "@/lib/format";

const PARTS = [
  ["portfolio_value", "A) Fon portföy değeri (FPD)"],
  ["cash_equivalents", "B) Hazır değerler"],
  ["receivables", "C) Alacaklar"],
  ["other_assets", "D) Diğer varlıklar"],
  ["liabilities", "E) Borçlar"],
] as const;

const TOLERANCE = decimalToScaled("1.00")!;

export function SummaryCard({ summary }: { summary: ReportSummary | null }) {
  if (!summary) return <Notice tone="warning" title="Özet tablo bulunamadı" />;

  let gap: bigint | null = BigInt(0);
  for (const [key] of PARTS) {
    const part = decimalToScaled(summary[key]);
    gap = gap === null || part === null ? null : gap + part;
  }
  const total = decimalToScaled(summary.total_value);
  gap = gap === null || total === null ? null : gap - total;
  const large = gap !== null && (gap < BigInt(0) ? -gap : gap) > TOLERANCE;

  return (
    <section className="rounded-lg border border-zinc-200 bg-white p-4">
      <h2 className="text-sm font-semibold">Fon toplam değer tablosu</h2>
      <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
        {PARTS.map(([key, label]) => (
          <div key={key}>
            <dt className="text-xs text-zinc-500">{label}</dt>
            <dd className="font-medium tabular-nums">{formatTL(summary[key])}</dd>
          </div>
        ))}
        <div>
          <dt className="text-xs text-zinc-500">Fon toplam değeri (FTD)</dt>
          <dd className="font-semibold tabular-nums">{formatTL(summary.total_value)}</dd>
        </div>
        <div className={large ? "rounded-md bg-amber-100 px-2 py-1 text-amber-900" : undefined}>
          <dt className={`text-xs ${large ? "text-amber-800" : "text-zinc-500"}`}>Fark (A+B+C+D+E − FTD)</dt>
          <dd className="font-medium tabular-nums">
            {gap === null ? "Hesaplanamadı" : formatTL(scaledToDecimal(gap))}
            {large && <span className="ml-1 text-xs">(1,00 TL toleransın üstünde)</span>}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-zinc-500">Kanıt (sayfa {summary.page})</dt>
          <dd className="truncate font-mono text-xs text-zinc-600" title={summary.quote}>
            {summary.quote}
          </dd>
        </div>
      </dl>
    </section>
  );
}
