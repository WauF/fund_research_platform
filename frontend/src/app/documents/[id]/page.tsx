// Screen 2: review and correction (SPEC-0004, REQ-24 to REQ-28).
import Link from "next/link";
import { Suspense } from "react";

import { CorrectedValue } from "@/components/review/CorrectedValue";
import { IssueList } from "@/components/review/IssueList";
import { ResolveForm } from "@/components/review/ResolveForm";
import { RowPanel } from "@/components/review/RowPanel";
import { RunSelector } from "@/components/review/RunSelector";
import { SummaryCard } from "@/components/review/SummaryCard";
import { DataError, Notice } from "@/components/Notice";
import { StatusBadge } from "@/components/StatusBadge";
import type { CorrectionField } from "@/lib/data/types";
import { latestCorrections } from "@/lib/corrections";
import {
  getDocument,
  getHoldings,
  listCorrections,
  listRuns,
  mockedFeatures,
  type Correction,
  type Holding,
  type IssueOut,
  type RecordStatus,
} from "@/lib/data";
import { formatDate, formatDateTime } from "@/lib/format";
import { REPORT_KIND_LABELS, WEIGHT_BASIS_LABELS } from "@/lib/labels";
import { firstParam, query } from "@/lib/url";

type Props = PageProps<"/documents/[id]">;

export default function ReviewPage(props: Props) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Doküman yükleniyor…</p>}>
      <Review {...props} />
    </Suspense>
  );
}

type View = { run?: string; status?: RecordStatus; row?: number };

function href(documentId: number, view: View): string {
  return `/documents/${documentId}${query({ run: view.run, status: view.status, row: view.row })}`;
}

async function Review({ params, searchParams }: Props) {
  const documentId = Number((await params).id);
  if (!Number.isInteger(documentId) || documentId < 1) {
    return <Notice tone="warning" title="Doküman bulunamadı">Geçersiz doküman numarası.</Notice>;
  }
  const search = await searchParams;
  const runParam = firstParam(search.run);
  const statusParam = firstParam(search.status);
  const status: RecordStatus | undefined =
    statusParam === "needs_review" || statusParam === "ok" ? statusParam : undefined;
  const rowParam = Number(firstParam(search.row));
  const selectedRow = Number.isInteger(rowParam) && rowParam > 0 ? rowParam : undefined;

  const [documentResult, runsResult] = await Promise.all([getDocument(documentId), listRuns(documentId)]);
  if (!documentResult.ok) {
    return documentResult.reason === "not_found" ? (
      <Notice tone="warning" title="Doküman bulunamadı">
        #{documentId}: {documentResult.message}
      </Notice>
    ) : (
      <DataError what="Doküman" message={documentResult.message} />
    );
  }
  const document = documentResult.data;
  const title = (
    <div>
      <p className="text-xs text-zinc-500">
        <Link href="/" className="hover:underline">
          Dokümanlar
        </Link>{" "}
        / #{document.id}
      </p>
      <h1 className="text-xl font-semibold">{document.original_filename}</h1>
    </div>
  );
  if (!runsResult.ok) {
    return (
      <div className="space-y-4">
        {title}
        <DataError what="Çıkarımlar" message={runsResult.message} />
      </div>
    );
  }
  const runs = runsResult.data;
  if (runs.length === 0) {
    return (
      <div className="space-y-4">
        {title}
        <Notice title="Çıkarım yok">Bu doküman için henüz bir çıkarım çalışması yok.</Notice>
      </div>
    );
  }

  const runId = runParam ?? runs[0].id;
  const [holdingsResult, correctionsResult, mocked] = await Promise.all([
    // The records after review: corrected values, reviewed rows ok; the status filter uses that.
    getHoldings(documentId, { runId, status, effective: true }),
    listCorrections(documentId, runId),
    mockedFeatures(),
  ]);
  const view: View = { run: runParam, status, row: selectedRow };

  if (!holdingsResult.ok) {
    return (
      <div className="space-y-4">
        {title}
        <RunSelector runs={runs} selected={runId} baseHref={href(documentId, { status })} />
        {holdingsResult.reason === "not_found" ? (
          <Notice tone="warning" title="Çıkarım bulunamadı">
            {holdingsResult.message}
          </Notice>
        ) : (
          <DataError what="Satırlar" message={holdingsResult.message} />
        )}
      </div>
    );
  }

  const { run, summary, holdings } = holdingsResult.data;
  const corrections: Correction[] = correctionsResult.ok ? correctionsResult.data : [];
  const correctedByRow = latestCorrections(corrections);
  // What is still open after review (#71): unresolved issues, and those a corrected value raised.
  const issuesByRow = new Map<number, IssueOut[]>();
  for (const issue of run.open_issues) {
    if (issue.row_no === null || issue.row_no === undefined) continue;
    issuesByRow.set(issue.row_no, [...(issuesByRow.get(issue.row_no) ?? []), issue]);
  }
  const isReport = (issue: IssueOut) => issue.row_no === null || issue.row_no === undefined;
  const reportIssues = run.issues.filter(isReport);
  const reportOpen = run.open_issues.filter(isReport);
  const reportResolution = corrections.findLast((item) => item.row_no === null);
  const mockCorrections = mocked.includes("corrections");

  // The fund code and the period come from the summary, or from the first holding.
  const source = summary ?? holdings[0];
  const fundCode = source?.fund_code;

  // The panel row can be outside the status filter: then read the full run.
  let panelRow: Holding | undefined;
  if (selectedRow !== undefined) {
    panelRow = holdings.find((item) => item.row_no === selectedRow);
    if (!panelRow && status) {
      const all = await getHoldings(documentId, { runId: run.id, effective: true });
      if (all.ok) panelRow = all.data.holdings.find((item) => item.row_no === selectedRow);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        {title}
        {fundCode && (
          <Link
            href={`/funds/${fundCode}`}
            className="rounded-md border border-sky-200 bg-sky-50 px-3 py-1.5 text-sm font-medium text-sky-800 hover:bg-sky-100"
          >
            Fon maruziyeti: {fundCode} →
          </Link>
        )}
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-lg border border-zinc-200 bg-white p-4 text-sm sm:grid-cols-4">
        <Field label="Fon kodu" value={fundCode ?? "—"} mono />
        <Field
          label="Dönem"
          value={source ? `${formatDate(source.period_start)} – ${formatDate(source.period_end)}` : "—"}
        />
        <Field label="Rapor türü" value={source ? (REPORT_KIND_LABELS[source.report_kind] ?? source.report_kind) : "—"} />
        <div>
          <dt className="text-xs text-zinc-500">Çıkarım</dt>
          <dd className="mt-1">
            <RunSelector runs={runs} selected={run.id} baseHref={href(documentId, { status })} />
          </dd>
        </div>
      </dl>

      <SummaryCard summary={summary} />

      {!correctionsResult.ok && <DataError what="Düzeltmeler" message={correctionsResult.message} />}

      {reportIssues.length > 0 && (
        <Notice
          tone="warning"
          title={
            reportOpen.length > 0
              ? `Rapor düzeyinde ${reportOpen.length} açık sorun`
              : `Rapor düzeyinde ${reportIssues.length} sorun`
          }
        >
          <div className="mt-2">
            <IssueList issues={reportOpen.length > 0 ? reportOpen : reportIssues} />
          </div>
          {reportResolution && reportOpen.length === 0 ? (
            <p className="mt-3 flex flex-wrap items-center gap-2 text-sm">
              <StatusBadge status="ok" label="incelendi" />
              <span>{reportResolution.note}</span>
              <span className="text-xs text-amber-800/70">
                {reportResolution.created_by} · {formatDateTime(reportResolution.created_at)}
              </span>
            </p>
          ) : (
            correctionsResult.ok && (
              <div className="mt-3 max-w-xl">
                <ResolveForm documentId={documentId} runId={run.id} rowNo={null} issues={reportOpen} />
              </div>
            )
          )}
        </Notice>
      )}

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-zinc-600">Satırlar:</span>
        <FilterLink active={!status} href={href(documentId, { run: runParam })}>
          Tümü ({run.holding_count})
        </FilterLink>
        <FilterLink active={status === "needs_review"} href={href(documentId, { run: runParam, status: "needs_review" })}>
          İnceleme bekleyen
        </FilterLink>
        <span
          className="ml-auto flex items-center gap-2"
          title={run.effective_status !== run.status ? `Doğrulama: ${run.status}, inceleme sonrası: ${run.effective_status}` : undefined}
        >
          Çıkarım durumu: <StatusBadge status={run.effective_status} />
        </span>
      </div>

      <div className={selectedRow !== undefined ? "grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,560px)]" : ""}>
        <HoldingsTable
          holdings={holdings}
          documentId={documentId}
          view={view}
          issuesByRow={issuesByRow}
          correctedByRow={correctedByRow}
          filtered={status !== undefined}
        />
        {selectedRow !== undefined && (
          <RowPanel
            key={`${run.id}:${selectedRow}`}
            documentId={documentId}
            runId={run.id}
            rowNo={selectedRow}
            row={panelRow}
            issues={issuesByRow.get(selectedRow) ?? []}
            corrections={corrections.filter((item) => item.row_no === selectedRow)}
            correctionsMock={mockCorrections}
            closeHref={href(documentId, { ...view, row: undefined })}
            summary={summary}
          />
        )}
      </div>
    </div>
  );
}

function Field({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-zinc-500">{label}</dt>
      <dd className={`mt-1 font-medium ${mono ? "font-mono" : ""}`}>{value}</dd>
    </div>
  );
}

function FilterLink({ active, href, children }: { active: boolean; href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      scroll={false}
      aria-current={active ? "page" : undefined}
      className={`rounded-full border px-3 py-1 ${active ? "border-zinc-900 bg-zinc-900 text-white" : "border-zinc-300 bg-white hover:bg-zinc-100"}`}
    >
      {children}
    </Link>
  );
}

function HoldingsTable({
  holdings,
  documentId,
  view,
  issuesByRow,
  correctedByRow,
  filtered,
}: {
  holdings: Holding[];
  documentId: number;
  view: View;
  issuesByRow: Map<number, IssueOut[]>;
  correctedByRow: Map<number, Partial<Record<CorrectionField, Correction>>>;
  filtered: boolean;
}) {
  if (holdings.length === 0) {
    return (
      <Notice title={filtered ? "İnceleme bekleyen satır yok" : "Satır yok"}>
        {filtered ? "Bu çıkarımda inceleme bekleyen satır yok." : "Bu çıkarımda satır yok."}
      </Notice>
    );
  }
  const head = "px-2 py-2 font-medium";
  return (
    <div className="min-w-0 overflow-x-auto rounded-lg border border-zinc-200 bg-white">
      <table className="w-full whitespace-nowrap text-left text-sm">
        <thead className="border-b border-zinc-200 bg-zinc-50 text-xs text-zinc-500">
          <tr>
            <th className={`${head} text-right`}>Satır</th>
            <th className={head}>Ad</th>
            <th className={head}>Varlık türü</th>
            <th className={head}>ISIN</th>
            <th className={head}>Fon kodu</th>
            <th className={`${head} text-right`}>Değer (TL)</th>
            <th className={`${head} text-right`}>Ağırlık (%)</th>
            <th className={head}>Taban</th>
            <th className={head}>Durum</th>
            <th className={`${head} text-right`}>Sorun</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {holdings.map((row) => {
            const issues = issuesByRow.get(row.row_no) ?? [];
            const corrected = correctedByRow.get(row.row_no) ?? {};
            const selected = view.row === row.row_no;
            const rowHref = href(documentId, { ...view, row: row.row_no });
            const background = selected
              ? "bg-sky-50 outline-2 -outline-offset-2 outline-sky-400"
              : row.status === "needs_review"
                ? "bg-amber-50 hover:bg-amber-100"
                : "hover:bg-zinc-50";
            const cell = (field: CorrectionField, align = "") => (
              <td className={`px-2 py-1.5 ${align}`}>
                <Link href={rowHref} scroll={false} className="block">
                  <CorrectedValue field={field} value={row[field] ?? null} correction={corrected[field]} />
                </Link>
              </td>
            );
            return (
              <tr key={row.row_no} className={`cursor-pointer ${background}`} aria-selected={selected}>
                <td className="px-2 py-1.5 text-right tabular-nums text-zinc-500">
                  <Link href={rowHref} scroll={false} className="block">
                    {row.row_no}
                  </Link>
                </td>
                <td className="max-w-64 px-2 py-1.5 font-medium">
                  <Link href={rowHref} scroll={false} className="block truncate" title={row.name}>
                    {row.name}
                  </Link>
                </td>
                {cell("asset_type")}
                {cell("isin", "font-mono text-xs")}
                {cell("held_fund_code", "font-mono text-xs")}
                {cell("value", "text-right tabular-nums")}
                {cell("weight", "text-right tabular-nums")}
                <td className="px-2 py-1.5 text-xs text-zinc-600" title={row.weight_basis}>
                  {WEIGHT_BASIS_LABELS[row.weight_basis] ?? row.weight_basis}
                </td>
                <td className="px-2 py-1.5">
                  <StatusBadge status={row.status} />
                </td>
                <td className="px-2 py-1.5 text-right tabular-nums">
                  {issues.length > 0 ? (
                    <span className="font-semibold text-amber-700">{issues.length}</span>
                  ) : (
                    <span className="text-zinc-400">0</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
