// Screen 3: fund exposure (SPEC-0004, REQ-30 to REQ-35).
import Link from "next/link";
import { Suspense } from "react";

import { ExposureExplorer } from "@/components/exposure/ExposureExplorer";
import { DataError, Notice } from "@/components/Notice";
import { PercentBar } from "@/components/PercentBar";
import { StatusBadge } from "@/components/StatusBadge";
import { getExposure } from "@/lib/data";
import { formatDate, formatPercent } from "@/lib/format";
import { UNRESOLVED_REASON_LABELS, WEIGHT_BASIS_LABELS } from "@/lib/labels";

type Props = PageProps<"/funds/[code]">;

export default function FundExposurePage(props: Props) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Maruziyet yükleniyor…</p>}>
      <FundExposure {...props} />
    </Suspense>
  );
}

async function FundExposure({ params }: Props) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const result = await getExposure(code, { includeGraph: true });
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
