// Row panel (SPEC-0004, REQ-28): all fields, the issues, the quote, the PDF page and the
// correction form. It opens with ?row=<row_no>.
import Link from "next/link";

import { Notice } from "@/components/Notice";
import { StatusBadge } from "@/components/StatusBadge";
import type { CorrectionField } from "@/lib/api/provisional";
import type { Correction, Holding, IssueOut } from "@/lib/data/types";
import { formatFieldValue, latestCorrections } from "@/lib/corrections";
import { CORRECTION_FIELD_LABELS, REPORT_KIND_LABELS, WEIGHT_BASIS_LABELS } from "@/lib/labels";
import { formatDate, formatDateTime } from "@/lib/format";

import { CorrectedValue } from "./CorrectedValue";
import { CorrectionForm } from "./CorrectionForm";
import { PdfViewer } from "./PdfViewer";

export function RowPanel({
  documentId,
  runId,
  rowNo,
  row,
  issues,
  corrections,
  correctionsMock,
  closeHref,
}: {
  documentId: number;
  runId: string;
  rowNo: number;
  row: Holding | undefined;
  issues: IssueOut[];
  corrections: Correction[];
  correctionsMock: boolean;
  closeHref: string;
}) {
  const header = (
    <div className="flex items-start justify-between gap-3 border-b border-zinc-200 px-4 py-3">
      <div>
        <p className="text-xs text-zinc-500">Satır {rowNo}</p>
        <h2 className="font-semibold">{row?.name ?? "Satır bulunamadı"}</h2>
      </div>
      <Link href={closeHref} scroll={false} className="rounded-md px-2 py-1 text-sm text-zinc-500 hover:bg-zinc-100" aria-label="Paneli kapat">
        ✕ Kapat
      </Link>
    </div>
  );
  if (!row) {
    return (
      <aside className="rounded-lg border border-zinc-200 bg-white">
        {header}
        <div className="p-4">
          <Notice tone="warning">Bu çıkarımda {rowNo} numaralı satır yok.</Notice>
        </div>
      </aside>
    );
  }

  const latest = latestCorrections(corrections).get(rowNo) ?? {};
  const corrected = (field: CorrectionField) => (
    <CorrectedValue field={field} value={row[field] ?? null} correction={latest[field]} align="start" />
  );
  const fields: [string, React.ReactNode][] = [
    ["Fon kodu (rapor)", <span key="f" className="font-mono">{row.fund_code}</span>],
    ["Dönem", `${formatDate(row.period_start)} – ${formatDate(row.period_end)}`],
    ["Rapor türü", REPORT_KIND_LABELS[row.report_kind] ?? row.report_kind],
    ["Sayfa", row.page],
    ["Varlık türü", corrected("asset_type")],
    ["ISIN", <span key="i" className="font-mono">{corrected("isin")}</span>],
    ["Enstrüman kodu", <span key="c" className="font-mono">{row.instrument_code ?? "—"}</span>],
    ["Fon kodu (look-through)", <span key="h" className="font-mono">{corrected("held_fund_code")}</span>],
    ["Nominal", row.nominal ?? "—"],
    ["Değer", corrected("value")],
    ["Para birimi", row.currency],
    ["Ağırlık", corrected("weight")],
    ["Ağırlık tabanı", `${WEIGHT_BASIS_LABELS[row.weight_basis] ?? row.weight_basis} (${row.weight_basis})`],
    ["Durum", <StatusBadge key="s" status={row.status} />],
  ];

  return (
    <aside className="space-y-4 rounded-lg border border-zinc-200 bg-white pb-4 xl:sticky xl:top-16">
      {header}
      <div className="space-y-4 px-4">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          {fields.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-zinc-500">{label}</dt>
              <dd className="font-medium">{value}</dd>
            </div>
          ))}
        </dl>

        {issues.length > 0 && (
          <Notice tone="warning" title={`${issues.length} sorun`}>
            <ul className="list-disc space-y-1 pl-5">
              {issues.map((issue, index) => (
                <li key={index}>
                  <code className="font-mono text-xs">{issue.code}</code>: {issue.message}
                </li>
              ))}
            </ul>
          </Notice>
        )}

        <div>
          <p className="text-xs text-zinc-500">PDF&apos;teki satır (sayfa {row.page})</p>
          <pre className="mt-1 whitespace-pre-wrap break-words rounded-md bg-zinc-900 p-3 font-mono text-xs text-zinc-100">{row.quote}</pre>
        </div>

        <PdfViewer documentId={documentId} page={row.page} quote={row.quote} />

        {corrections.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold">Düzeltmeler</h3>
            <ul className="mt-2 divide-y divide-zinc-100 rounded-md border border-zinc-200 text-sm">
              {[...corrections].reverse().map((item) => (
                <li key={item.id} className="px-3 py-2">
                  <p>
                    <span className="font-medium">{CORRECTION_FIELD_LABELS[item.field] ?? item.field}</span>:{" "}
                    <s className="text-zinc-400">{formatFieldValue(item.field, item.old_value)}</s> →{" "}
                    <span className="font-semibold text-sky-800">{formatFieldValue(item.field, item.new_value)}</span>{" "}
                    <StatusBadge status="corrected" label="düzeltildi" />
                  </p>
                  <p className="text-xs text-zinc-600">
                    {item.note} · {formatDateTime(item.created_at)}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )}

        <CorrectionForm documentId={documentId} runId={runId} row={row} />
        {correctionsMock && (
          <p className="text-xs text-fuchsia-800">Düzeltmeler şu an mock: sunucu yeniden başlayınca silinir.</p>
        )}
      </div>
    </aside>
  );
}
