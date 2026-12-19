// Screen 3: fund exposure (SPEC-0004, REQ-30 to REQ-35).
import Link from "next/link";
import { Suspense } from "react";

import { ExposureExplorer } from "@/components/exposure/ExposureExplorer";
import { PeriodSelect } from "@/components/exposure/PeriodSelect";
import { DataError, Notice } from "@/components/Notice";
import { PercentBar } from "@/components/PercentBar";
import { StatusBadge } from "@/components/StatusBadge";
import { defaultAsOf, getExposure, getFundPeriods, isIsoDate, type ExposureAnalytics, type FundOverlap } from "@/lib/data";
import { formatDate, formatPercent, formatWeight, formatWeightPrecise, parseFundCodeInput } from "@/lib/format";
import { UNRESOLVED_REASON_LABELS, WEIGHT_BASIS_LABELS } from "@/lib/labels";
import { firstParam, LATEST_AS_OF, query } from "@/lib/url";

type Props = PageProps<"/funds/[code]">;

export default function FundExposurePage(props: Props) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Maruziyet yükleniyor…</p>}>
      <FundExposure {...props} />
    </Suspense>
  );
}

// HHI on the usual 0–10.000 scale (fraction × 10.000), and the effective position count 1 / HHI.
const hhiFormat = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
const countFormat = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 });

async function FundExposure({ params, searchParams }: Props) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const search = await searchParams;
  const compareText = firstParam(search.compare)?.trim() ?? "";
  const parsedCompare = compareText ? parseFundCodeInput(compareText) : null;
  const compareWith = parsedCompare?.ok ? parsedCompare.value : undefined;
  // The date in the URL wins; "latest" or no DEFAULT_AS_OF opens the newest report (#92).
  const rawAsOf = firstParam(search.as_of)?.trim() ?? "";
  const asOfInvalid = rawAsOf !== "" && rawAsOf !== LATEST_AS_OF && !isIsoDate(rawAsOf);
  const asOf = rawAsOf === "" ? ((await defaultAsOf()) ?? undefined) : isIsoDate(rawAsOf) ? rawAsOf : undefined;
  // The "not reviewed yet" view also uses reports that still need review: a draft (decision 0017).
  const unreviewed = firstParam(search.unreviewed) === "1";
  const viewParam = unreviewed ? "1" : undefined;
  const [first, periods] = await Promise.all([
    getExposure(code, { includeGraph: true, compareWith, asOf, includeUnreviewed: unreviewed }),
    getFundPeriods(code, unreviewed),
  ]);
  let result = first;
  const periodEnds = periods.ok ? periods.data.periods.map((period) => period.period_end) : [];
  // A compare fund without exposure data must not hide the root fund: load it without overlap.
  let compareMissing = false;
  if (!result.ok && result.reason === "not_found" && compareWith) {
    const withoutCompare = await getExposure(code, { includeGraph: true, asOf, includeUnreviewed: unreviewed });
    if (withoutCompare.ok) {
      result = withoutCompare;
      compareMissing = true;
    }
  }
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href="/funds" className="hover:underline">
        Fon maruziyeti
      </Link>{" "}
      / {code}
    </p>
  );
  // Nothing reviewed to show: a live research's reports may only need review yet (#77).
  const draftAvailable =
    !result.ok &&
    result.reason === "not_found" &&
    !unreviewed &&
    (await getExposure(code, { includeGraph: false, asOf, includeUnreviewed: true })).ok;
  if (!result.ok) {
    return (
      <div className="space-y-4">
        {back}
        {draftAvailable && (
          <Notice tone="warning" title="İncelenmiş rapor yok; incelenmemiş taslak görünüm var">
            Fonun ya da alt fonlarının raporları henüz incelenmedi.{" "}
            <Link
              href={`/funds/${code}${query({ as_of: rawAsOf || undefined, unreviewed: "1" })}`}
              className="font-medium text-sky-800 underline"
            >
              Taslak görünümü aç
            </Link>{" "}
            ya da raporları inceleme ekranında inceleyin.
          </Notice>
        )}
        {draftAvailable ? null : result.reason === "not_found" && asOf && periodEnds.length > 0 ? (
          <>
            <Notice tone="warning" title={`${formatDate(asOf)} için maruziyet yok`}>
              {result.message}
            </Notice>
            <PeriodSelect code={code} periods={periodEnds} selected={asOf} compare={compareText} unreviewed={unreviewed} />
          </>
        ) : result.reason === "not_found" ? (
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
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          {back}
          <h1 className="flex items-center gap-3 text-xl font-semibold">
            <span className="font-mono">{exposure.root_fund}</span>
            <StatusBadge status={exposure.status} />
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <PeriodSelect
            code={code}
            periods={periodEnds}
            selected={asOf ?? null}
            compare={compareText}
            unreviewed={unreviewed}
          />
          <Link
            href={`/funds/${code}${query({ as_of: rawAsOf || undefined, compare: compareText || undefined, unreviewed: unreviewed ? undefined : "1" })}`}
            className={`rounded-md border px-2 py-1.5 text-sm ${unreviewed ? "border-amber-400 bg-amber-50 text-amber-900" : "border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-100"}`}
            title="Karar 0017: inceleme bekleyen raporları da kullanan taslak görünüm"
          >
            {unreviewed ? "Yalnız incelenmiş" : "İncelenmemişler dahil"}
          </Link>
          <form method="get" className="flex flex-wrap items-center gap-2">
            {rawAsOf && <input type="hidden" name="as_of" value={rawAsOf} />}
            {unreviewed && <input type="hidden" name="unreviewed" value="1" />}
            <label htmlFor="compare" className="sr-only">
              Overlap için karşılaştırılacak fon
            </label>
            <input
              id="compare"
              name="compare"
              defaultValue={compareText}
              placeholder="Örn. GTM"
              pattern="[A-Za-z0-9]{2,6}"
              className="w-32 rounded-md border border-zinc-300 bg-white px-3 py-1.5 font-mono text-sm uppercase"
            />
            <button className="rounded-md bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-800">
              Overlap karşılaştır
            </button>
            {compareText && (
              <Link href={`/funds/${code}${query({ as_of: rawAsOf, unreviewed: viewParam })}`} className="px-2 py-1.5 text-sm text-zinc-600 hover:underline">
                Temizle
              </Link>
            )}
            {parsedCompare && !parsedCompare.ok && (
              <span className="basis-full text-right text-xs text-red-700">{parsedCompare.error}</span>
            )}
          </form>
        </div>
      </div>

      {unreviewed && (
        <Notice tone="warning" title="Taslak: incelenmemiş raporlar dahil">
          Bu görünüm inceleme bekleyen raporları da kullanır (karar 0017). Sayılar doğrulanmadı; raporda ya da
          sunumda yalnız incelenmiş görünümün sayıları kullanılır. Hangi raporların incelenmediği girdilerde
          &quot;incelenmedi&quot; olarak işaretli.
        </Notice>
      )}

      {asOfInvalid && (
        <Notice tone="warning" title="Geçersiz tarih">
          <span className="font-mono">as_of={rawAsOf}</span> YYYY-AA-GG biçiminde değil; en yeni rapor gösteriliyor.
        </Notice>
      )}

      {compareMissing && compareWith && (
        <Notice tone="warning" title={`${compareWith} için maruziyet verisi yok`}>
          Overlap hesaplanamadı.
        </Notice>
      )}

      <section className="grid gap-4 rounded-lg border border-zinc-200 bg-white p-4 text-sm sm:grid-cols-3">
        <div>
          <p className="text-xs text-zinc-500">Referans tarihi</p>
          <p className="font-medium">{formatDate(exposure.reference_date)}</p>
          {asOf && asOf !== exposure.reference_date && (
            <p className="text-xs text-zinc-500">istenen tarih: {formatDate(asOf)}</p>
          )}
        </div>
        <div>
          <p className="text-xs text-zinc-500">Ağırlık tabanı</p>
          <p className="font-medium" title={basis ?? undefined}>
            {basis ? (WEIGHT_BASIS_LABELS[basis] ?? basis) : "—"}
          </p>
        </div>
        <div>
          <p className="text-xs text-zinc-500">Toplam</p>
          <p className="font-semibold tabular-nums">{formatPercent(exposure.total)}</p>
        </div>
        <div className="sm:col-span-3" title="Açılabilen ağırlığın oranı">
          <div className="flex items-baseline justify-between">
            <p className="text-xs text-zinc-500">Kapsama</p>
            <p className="font-semibold tabular-nums">{formatPercent(exposure.coverage)}</p>
          </div>
          <div className="mt-1">
            <PercentBar value={exposure.coverage} tone="bg-emerald-500" />
          </div>
        </div>
      </section>

      {exposure.analytics && <AnalyticsPanel analytics={exposure.analytics} overlap={exposure.overlap ?? null} />}

      {exposure.status === "not_ready" && (
        <Notice tone="warning" title="Sonuç henüz hazır değil">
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
                      <td className="px-3 py-1.5 text-right tabular-nums" title={formatWeightPrecise(item.weight)}>
                        {formatWeight(item.weight)}
                      </td>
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
                      {input.reviewed === false && (
                        <span className="ml-2 rounded border border-amber-300 bg-amber-50 px-1 text-xs text-amber-900">
                          incelenmedi
                        </span>
                      )}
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
  const effective = (value: number) => (value > 0 ? countFormat.format(1 / value) : "—");
  return (
    <section className="space-y-3 rounded-lg border border-zinc-200 bg-white p-4 text-sm">
      <h2 className="font-semibold">Look-through özeti</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <Metric
          label="Matris kontrolü"
          value={method.matches ? "Uyumlu" : "Uyumsuz"}
          tone={method.matches ? "text-emerald-700" : "text-red-700"}
          detail={`Fark ${formatWeight(method.max_abs_difference)}`}
          title={`Recursive toplam ${formatPercent(method.recursive_total)}, matris toplamı ${formatPercent(method.matrix_total)}`}
        />
        <Metric
          label="Yoğunlaşma (HHI): raporlanan → etkin"
          value={`${hhiFormat.format(hhi.direct * 10_000)} → ${hhiFormat.format(hhi.lookthrough * 10_000)}`}
          detail={concentration}
          title="Herfindahl-Hirschman endeksi, 0–10.000 ölçeğinde. Yükseldikçe portföy daha az varlıkta yoğunlaşır."
        />
        <Metric
          label="Etkin pozisyon sayısı"
          value={`${effective(hhi.direct)} → ${effective(hhi.lookthrough)}`}
          title="1 / HHI: portföyün eşit ağırlıklı kaç pozisyona denk olduğu"
        />
      </div>
      {overlap && (
        <div className="border-t border-zinc-100 pt-3">
          <h3
            className="mb-2 font-semibold"
            title="İki fonun etkin dağılımlarında ortak payların minimumlarının toplamı"
          >
            {overlap.fund_code} ile overlap: {formatPercent(overlap.score)}
          </h3>
          {overlap.shared.length === 0 ? (
            <p className="text-zinc-600">Ortak pozisyon yok.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {overlap.shared.slice(0, 10).map((item) => (
                <span key={item.key} className="rounded-md bg-sky-50 px-2 py-1 text-xs text-sky-900 ring-1 ring-sky-200">
                  {item.label} {formatWeight(item.weight)}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function Metric({
  label,
  value,
  detail,
  tone = "",
  title,
}: {
  label: string;
  value: string;
  detail?: string;
  tone?: string;
  title?: string;
}) {
  return (
    <div className="rounded-md bg-zinc-50 p-3 ring-1 ring-zinc-200" title={title}>
      <p className="text-xs text-zinc-500">{label}</p>
      <p className={`mt-1 font-semibold tabular-nums ${tone}`}>{value}</p>
      {detail && <p className="mt-1 text-xs text-zinc-500">{detail}</p>}
    </div>
  );
}
