// Risk of a fund's look-through leaves (#70): variance contributions, correlation of the heaviest
// holdings, and how much of the fund the estimate covers. Never the fund's total risk.
import Link from "next/link";
import { Suspense } from "react";

import { DataError, Notice } from "@/components/Notice";
import { getRisk, type RiskResponse } from "@/lib/data";
import { formatDate, formatPercent, formatWeight } from "@/lib/format";
import { firstParam, query } from "@/lib/url";

type Props = PageProps<"/funds/[code]/risk">;

const WEEKS_PER_YEAR = 52;
const EXCLUSION_LABELS: Record<string, string> = {
  no_series: "getiri serisi yok",
  short: "52 haftadan kısa seri",
  constant: "hiç değişmeyen seri",
};
const COVERAGE_PARTS = [
  { key: "observed", label: "Kendi serisi", tone: "bg-emerald-500" },
  { key: "proxy", label: "Vekil seri", tone: "bg-sky-400" },
  { key: "none", label: "Tahmin yok", tone: "bg-zinc-300" },
] as const;

export default function FundRiskPage(props: Props) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Risk yükleniyor…</p>}>
      <FundRisk {...props} />
    </Suspense>
  );
}

async function FundRisk({ params, searchParams }: Props) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const asOf = firstParam((await searchParams).as_of)?.trim() || undefined;
  const result = await getRisk(code, { asOf });
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href="/funds" className="hover:underline">
        Fon maruziyeti
      </Link>{" "}
      /{" "}
      <Link href={`/funds/${code}${query({ as_of: asOf })}`} className="hover:underline">
        {code}
      </Link>{" "}
      / risk
    </p>
  );
  if (!result.ok) {
    return (
      <div className="space-y-4">
        {back}
        {result.reason === "not_found" ? (
          <Notice tone="warning" title="Bu fon için risk tahmini yok">
            Önce maruziyeti açılmış olmalı; getiri verisi olmayan yapraklar için tahmin yapılmaz.
          </Notice>
        ) : (
          <DataError what="Risk" message={result.message} />
        )}
      </div>
    );
  }
  const risk = result.data;
  return (
    <div className="space-y-5">
      <div>
        {back}
        <h1 className="text-xl font-semibold">
          <span className="font-mono">{risk.root_fund}</span> risk analizi
        </h1>
      </div>

      <Summary risk={risk} />
      <Notice tone="info">
        Bu sayı fonun <strong>toplam riski değildir</strong>: yalnız getiri serisi olan yaprakların haftalık TL
        getirilerinden hesaplanır ({formatPercent(risk.coverage.observed + risk.coverage.proxy)}); kalan pay için
        tahmin yoktur. Toplam riske alt ya da üst sınır da değildir.
      </Notice>
      {risk.warnings.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-amber-900">
          {risk.warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      )}
      <Contributions risk={risk} />
      <Correlation risk={risk} />
      <Excluded risk={risk} />
    </div>
  );
}

function Summary({ risk }: { risk: RiskResponse }) {
  return (
    <section className="grid gap-4 rounded-lg border border-zinc-200 bg-white p-4 text-sm sm:grid-cols-4">
      <Field
        label="Yıllık oynaklık (σ·√52)"
        value={risk.annual_volatility === null ? "—" : formatPercent(risk.annual_volatility)}
        strong
      />
      <Field label="Haftalık σ" value={risk.volatility === null ? "—" : formatPercent(risk.volatility)} />
      <Field label="Dönem" value={`${formatDate(risk.start)} – ${formatDate(risk.end)}`} />
      <Field label="Hafta / kaynak" value={`${risk.weeks} hafta · ${risk.source}`} />
      <div className="sm:col-span-4">
        <p className="mb-1 text-xs text-zinc-500">Fonun ne kadarı hesapta</p>
        <div className="flex h-3 w-full overflow-hidden rounded-full bg-zinc-100" aria-hidden>
          {COVERAGE_PARTS.map((part) => (
            <div key={part.key} className={part.tone} style={{ width: `${risk.coverage[part.key] * 100}%` }} />
          ))}
        </div>
        <ul className="mt-1 flex flex-wrap gap-4 text-xs text-zinc-600">
          {COVERAGE_PARTS.map((part) => (
            <li key={part.key} className="flex items-center gap-1">
              <span className={`inline-block h-2 w-2 rounded-full ${part.tone}`} />
              {part.label} <span className="tabular-nums">{formatPercent(risk.coverage[part.key])}</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function Field({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div>
      <p className="text-xs text-zinc-500">{label}</p>
      <p className={strong ? "text-lg font-semibold tabular-nums" : "font-medium tabular-nums"}>{value}</p>
    </div>
  );
}

function Contributions({ risk }: { risk: RiskResponse }) {
  const largest = Math.max(...risk.leaves.map((leaf) => Math.abs(leaf.share ?? 0)), 0);
  return (
    <section className="space-y-2">
      <h2 className="font-semibold">Varyans katkıları ({risk.leaves.length})</h2>
      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-zinc-200 text-xs text-zinc-500">
            <tr>
              <th className="px-3 py-2 font-medium">Varlık</th>
              <th className="px-3 py-2 text-right font-medium">Ağırlık</th>
              <th className="px-3 py-2 font-medium">Seri</th>
              <th className="px-3 py-2 text-right font-medium" title="Yaprağın kendi getirisinin yıllık oynaklığı">
                Oynaklık (yıllık)
              </th>
              <th className="px-3 py-2 text-right font-medium" title="wᵢ(Σw)ᵢ / σ²; toplamları %100">
                Varyans payı
              </th>
              <th className="w-40 px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {risk.leaves.map((leaf) => (
              <tr key={leaf.key} className="border-b border-zinc-100 last:border-0">
                <td className="px-3 py-2">
                  <span className="font-medium">{leaf.label}</span>
                  <span className="ml-2 font-mono text-xs text-zinc-500">{leaf.key.replace(/^[A-Z]+:/, "")}</span>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{formatWeight(leaf.weight)}</td>
                <td className="px-3 py-2 text-xs">
                  {leaf.status === "observed" ? (
                    <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-emerald-800">kendi</span>
                  ) : (
                    <span
                      className="rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-sky-800"
                      title={`Vekil: ${leaf.proxy_for ?? "?"} (${leaf.source})`}
                    >
                      vekil: {leaf.proxy_for ?? "?"}
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {formatPercent(leaf.volatility * Math.sqrt(WEEKS_PER_YEAR))}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{leaf.share === null ? "—" : formatPercent(leaf.share)}</td>
                <td className="px-3 py-2">
                  <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-100" aria-hidden>
                    <div
                      className={(leaf.share ?? 0) < 0 ? "h-full bg-emerald-500" : "h-full bg-rose-400"}
                      style={{ width: `${largest ? (Math.abs(leaf.share ?? 0) / largest) * 100 : 0}%` }}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-zinc-500">
        Negatif pay riski azaltan pozisyondur (ör. bir hedge). Varyans haftalık TL getirilerinden, örneklem kovaryansıyla.
      </p>
    </section>
  );
}

function cellTone(value: number): string {
  if (value >= 0.999) return "bg-zinc-800 text-white";
  if (value >= 0.6) return "bg-rose-300";
  if (value >= 0.3) return "bg-rose-100";
  if (value > -0.3) return "bg-white";
  return "bg-emerald-100";
}

function Correlation({ risk }: { risk: RiskResponse }) {
  const { items, values } = risk.correlation;
  if (items.length < 2) return null;
  const correlationFormat = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (
    <section className="space-y-2">
      <h2 className="font-semibold">Korelasyon (en ağır {items.length} kalem)</h2>
      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white p-2">
        <table className="text-xs">
          <thead>
            <tr>
              <th />
              {items.map((item, index) => (
                <th key={item.key} className="px-1 py-1 font-mono font-medium text-zinc-500" title={item.label}>
                  {index + 1}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.map((item, row) => (
              <tr key={item.key}>
                <th className="max-w-64 truncate px-2 py-1 text-left font-normal" title={item.label}>
                  <span className="mr-1 font-mono text-zinc-500">{row + 1}</span>
                  {item.label}
                  {item.members > 1 && <span className="ml-1 text-zinc-500">({item.members} yaprak)</span>}
                </th>
                {values[row].map((value, column) => (
                  <td key={column} className={`w-12 px-1 py-1 text-center tabular-nums ${cellTone(value)}`}>
                    {correlationFormat.format(value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-zinc-500">
        Aynı vekil seriyi kullanan yapraklar tek satırda toplanır: aralarındaki korelasyon ölçüm değil, vekilin sonucudur.
        {risk.leaves.length + risk.excluded.length > risk.weeks &&
          " Yaprak sayısı hafta sayısından fazla: kovaryans matrisi tekil, tek tek korelasyonlar gürültülüdür."}
      </p>
    </section>
  );
}

function Excluded({ risk }: { risk: RiskResponse }) {
  if (risk.excluded.length === 0) return null;
  return (
    <details className="rounded-lg border border-zinc-200 bg-white p-3 text-sm">
      <summary className="cursor-pointer font-semibold">
        Hesaba girmeyenler ({risk.excluded.length}, {formatPercent(risk.coverage.none)})
      </summary>
      <ul className="mt-2 divide-y divide-zinc-100">
        {risk.excluded.map((leaf) => (
          <li key={leaf.key} className="flex items-center gap-3 py-1.5">
            <span className="flex-1">{leaf.label}</span>
            <span className="text-xs text-zinc-500">{EXCLUSION_LABELS[leaf.reason] ?? leaf.reason}</span>
            <span className="w-20 text-right tabular-nums">{formatWeight(leaf.weight)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
