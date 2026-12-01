// Screen 3: fund exposure (SPEC-0004, REQ-30 to REQ-35).
import Link from "next/link";
import { Suspense } from "react";

import { ExposureExplorer } from "@/components/exposure/ExposureExplorer";
import { DataError, Notice } from "@/components/Notice";
import { PercentBar } from "@/components/PercentBar";
import { StatusBadge } from "@/components/StatusBadge";
import { getExposure, type ExposureAnalytics, type FundOverlap } from "@/lib/data";
import { formatDate, formatPercent, parseFundCodeInput } from "@/lib/format";
import { UNRESOLVED_REASON_LABELS, WEIGHT_BASIS_LABELS } from "@/lib/labels";

type Props = PageProps<"/funds/[code]">;

export default function FundExposurePage(props: Props) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Maruziyet yükleniyor…</p>}>
      <FundExposure {...props} />
    </Suspense>
  );
}

const decimal = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 4, maximumFractionDigits: 6 });

async function FundExposure({ params, searchParams }: Props) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const rawCompare = (await searchParams).compare;
  const compareText = (Array.isArray(rawCompare) ? rawCompare[0] : rawCompare)?.trim() ?? "";
  const parsedCompare = compareText ? parseFundCodeInput(compareText) : null;
  const compareWith = parsedCompare?.ok ? parsedCompare.value : undefined;
  const result = await getExposure(code, { includeGraph: true, compareWith });
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href="/funds" className="hover:underline">
        Fon maruziyeti
      </Link>{" "}
      / {code}
    </p>
  );
  if (!result.ok) {
    return (
      <div className="space-y-4">
        {back}
        {result.reason === "not_found" ? (
          <Notice tone="warning" title="Bu fon için maruziyet verisi yok">
            Fon kodu: <span className="font-mono font-semibold">{code}</span>
          </Notice>
        ) : (
          <DataError what="Maruziyet" message={result.message} />
        )}
      </div>
    );
  }

  const exposure = result.data;
  const basis = exposure.weight_basis;

  return (
    <div className="space-y-5">
      <div>
        {back}
        <h1 className="flex items-center gap-3 text-xl font-semibold">
          <span className="font-mono">{exposure.root_fund}</span>
          <StatusBadge status={exposure.status} />
        </h1>
      </div>

      <form method="get" className="flex flex-wrap items-end gap-2 rounded-lg border border-zinc-200 bg-white p-3">
        <label className="text-sm">
          <span className="mb-1 block text-xs text-zinc-500">Overlap için karşılaştırılacak fon</span>
          <input
            name="compare"
            defaultValue={compareText}
            placeholder="Örn. GTM"
            pattern="[A-Za-z0-9]{2,6}"
            className="w-40 rounded-md border border-zinc-300 px-3 py-1.5 font-mono uppercase"
          />
        </label>
        <button className="rounded-md bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-800">
          Karşılaştır
        </button>
        {compareText && (
          <Link href={`/funds/${code}`} className="px-2 py-1.5 text-sm text-zinc-600 hover:underline">
            Temizle
          </Link>
        )}
        {parsedCompare && !parsedCompare.ok && <span className="text-xs text-red-700">{parsedCompare.error}</span>}
      </form>

      <section className="grid gap-4 rounded-lg border border-zinc-200 bg-white p-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <p className="text-xs text-zinc-500">Kök fon</p>
          <p className="font-mono font-semibold">{exposure.root_fund}</p>
        </div>
        <div>
          <p className="text-xs text-zinc-500">Referans tarihi</p>
          <p className="font-medium">{formatDate(exposure.reference_date)}</p>
        </div>
        <div>
          <p className="text-xs text-zinc-500">Ağırlık tabanı</p>
          <p className="font-medium">{basis ? `${WEIGHT_BASIS_LABELS[basis] ?? basis} (${basis})` : "—"}</p>
        </div>
        <div>
          <p className="text-xs text-zinc-500">Toplam</p>
          <p className="font-semibold tabular-nums">{formatPercent(exposure.total)}</p>
        </div>
        <div className="sm:col-span-2 lg:col-span-4">
          <div className="flex items-baseline justify-between">
            <p className="text-xs text-zinc-500">Kapsama (coverage)</p>
            <p className="font-semibold tabular-nums">{formatPercent(exposure.coverage)}</p>
          </div>
          <div className="mt-1">
            <PercentBar value={exposure.coverage} tone="bg-emerald-500" />
          </div>
          <p className="mt-1 text-xs text-zinc-500">Açılabilen ağırlığın oranı.</p>
        </div>
      </section>

      {exposure.analytics && <AnalyticsPanel analytics={exposure.analytics} overlap={exposure.overlap ?? null} />}

      {exposure.status === "not_ready" && (
        <Notice tone="warning" title="Sonuç henüz hazır değil (not_ready)">
          {exposure.warnings.length > 0 && (
            <ul className="list-disc space-y-1 pl-5">
              {exposure.warnings.map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          )}
          <p className="mt-1">İnceleme bekleyen satır sayısı: {exposure.review_rows.length}</p>
        </Notice>
      )}
      {exposure.status === "ready" && exposure.warnings.length > 0 && (
        <Notice tone="info" title="Uyarılar">
          <ul className="list-disc space-y-1 pl-5">
            {exposure.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </Notice>
      )}

      <ExposureExplorer exposures={exposure.exposures} graph={exposure.graph} />

      <div className="grid gap-5 lg:grid-cols-2">
        <section>
          <h2 className="mb-2 text-sm font-semibold">Açılamayan fonlar ({exposure.unresolved.length})</h2>
          {exposure.unresolved.length === 0 ? (
            <Notice>Açılamayan fon yok.</Notice>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-zinc-200 bg-zinc-50 text-xs text-zinc-500">
                  <tr>
                    <th className="px-3 py-2 font-medium">Fon kodu</th>
                    <th className="px-3 py-2 text-right font-medium">Ağırlık (%)</th>
                    <th className="px-3 py-2 font-medium">Neden</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100">
                  {exposure.unresolved.map((item) => (
                    <tr key={`${item.fund_code}:${item.reason}`}>
                      <td className="px-3 py-1.5 font-mono">{item.fund_code}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{formatPercent(item.weight)}</td>
                      <td className="px-3 py-1.5">
                        <StatusBadge
                          status={item.reason === "no_report" ? "unresolved" : "cut_off"}
                          label={UNRESOLVED_REASON_LABELS[item.reason] ?? item.reason}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section>
          <h2 className="mb-2 text-sm font-semibold">Girdiler ({exposure.inputs.length})</h2>
          <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-zinc-200 bg-zinc-50 text-xs text-zinc-500">
                <tr>
                  <th className="px-3 py-2 font-medium">Fon kodu</th>
                  <th className="px-3 py-2 font-medium">Dönem sonu</th>
                  <th className="px-3 py-2 font-medium">Çıkarım</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {exposure.inputs.map((input) => (
                  <tr key={input.fund_code}>
                    <td className="px-3 py-1.5 font-mono">
                      {input.document_id !== null ? (
                        <Link href={`/documents/${input.document_id}`} className="font-semibold text-sky-700 hover:underline">
                          {input.fund_code}
                        </Link>
                      ) : (
                        input.fund_code
                      )}
                    </td>
                    <td className="px-3 py-1.5 tabular-nums">
                      {input.period_end ? formatDate(input.period_end) : <span className="text-zinc-400">Rapor yok</span>}
                    </td>
                    <td className="px-3 py-1.5 font-mono text-xs text-zinc-600">
                      {input.extraction_run_id ? input.extraction_run_id.slice(0, 8) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}

function AnalyticsPanel({ analytics, overlap }: { analytics: ExposureAnalytics; overlap: FundOverlap | null }) {
  const method = analytics.method_comparison;
  const hhi = analytics.hhi;
  const concentration = hhi.change > 0 ? "Yoğunlaşma arttı" : hhi.change < 0 ? "Çeşitlenme arttı" : "Değişmedi";
  return (
    <section className="space-y-3 rounded-lg border border-zinc-200 bg-white p-4 text-sm">
      <div>
        <h2 className="font-semibold">Look-through doğrulaması ve risk özeti</h2>
        <p className="text-xs text-zinc-500">
          Recursive sonuç bağımsız matris çözümüyle kontrol edilir; HHI yükseldikçe portföy daha az varlıkta yoğunlaşır.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Metric label="Matris kontrolü" value={method.matches ? "Uyumlu" : "Uyumsuz"} detail={`En büyük fark: ${method.max_abs_difference.toExponential(2)}`} />
        <Metric label="Recursive / matris toplamı" value={`${formatPercent(method.recursive_total)} / ${formatPercent(method.matrix_total)}`} detail={`Tolerans: ${method.tolerance.toExponential(1)}`} />
        <Metric label="HHI: raporlanan → etkin" value={`${decimal.format(hhi.direct)} → ${decimal.format(hhi.lookthrough)}`} detail={concentration} />
        <Metric label="Yaklaşık etkin pozisyon" value={hhi.lookthrough > 0 ? decimal.format(1 / hhi.lookthrough) : "—"} detail="1 / look-through HHI" />
      </div>
      {overlap && (
        <div className="border-t border-zinc-100 pt-3">
          <h3 className="font-semibold">
            {overlap.fund_code} ile overlap: {formatPercent(overlap.score)}
          </h3>
          <p className="mb-2 text-xs text-zinc-500">
            İki fonun normalize edilmiş etkin dağılımlarında ortak kalan payların minimumlarının toplamı.
          </p>
          {overlap.shared.length === 0 ? (
            <p className="text-zinc-600">Ortak etkin pozisyon yok.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {overlap.shared.slice(0, 10).map((item) => (
                <span key={item.key} className="rounded-md bg-sky-50 px-2 py-1 text-xs text-sky-900 ring-1 ring-sky-200">
                  {item.label} {formatPercent(item.weight)}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-md bg-zinc-50 p-3 ring-1 ring-zinc-200">
      <p className="text-xs text-zinc-500">{label}</p>
      <p className="mt-1 font-semibold tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-zinc-500">{detail}</p>
    </div>
  );
}
