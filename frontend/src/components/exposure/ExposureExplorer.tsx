"use client";

// Exposures table and graph (SPEC-0004, REQ-32, REQ-35). A click on a row shows its paths; a
// click on a graph node selects the same row.
import dynamic from "next/dynamic";
import Link from "next/link";
import { Fragment, useMemo, useState } from "react";

import { PercentBar } from "@/components/PercentBar";
import { StatusBadge } from "@/components/StatusBadge";
import type { Exposure, ExposureGraph as Graph } from "@/lib/data";
import { formatWeight, formatWeightPrecise } from "@/lib/format";
import { assetTypeLabel } from "@/lib/labels";

import { SUMMARY_NODE_LIMIT, SUMMARY_TOP, summarizeGraph } from "./graphSummary";

// vis-network uses the DOM: load it only in the browser, no server rendering of the graph.
const ExposureGraph = dynamic(() => import("./ExposureGraph").then((module) => module.ExposureGraph), {
  ssr: false,
  loading: () => <GraphPlaceholder text="Graf yükleniyor…" />,
});

function GraphPlaceholder({ text }: { text: string }) {
  return (
    <div className="flex h-[min(520px,70vh)] min-h-[320px] items-center justify-center rounded-lg border border-dashed border-zinc-300 bg-white text-sm text-zinc-500">
      {text}
    </div>
  );
}

// Only rows that are not plain assets get a badge: on most rows it would repeat "varlık".
const KIND_LABELS: Partial<Record<Exposure["kind"], string>> = {
  unresolved: "açılamadı",
  cut_off: "eşik altı",
};

export function ExposureExplorer({ exposures, graph }: { exposures: Exposure[]; graph: Graph | null }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [graphNote, setGraphNote] = useState<string | null>(null);
  const [fullGraph, setFullGraph] = useState(false);

  const labels = useMemo(() => new Map((graph?.nodes ?? []).map((node) => [node.key, node.label])), [graph]);
  const maxWeight = useMemo(() => Math.max(0, ...exposures.map((item) => Math.abs(item.weight))), [exposures]);
  const exposureKeys = useMemo(() => new Set(exposures.map((item) => item.key)), [exposures]);
  // A large tree is unreadable as a whole (IRF: 737 nodes): open it as the paths of the largest
  // exposures, with the full graph one click away.
  const large = (graph?.nodes.length ?? 0) > SUMMARY_NODE_LIMIT;
  const shownGraph = useMemo(
    () => (graph && large && !fullGraph ? summarizeGraph(graph, exposures, SUMMARY_TOP) : graph),
    [graph, large, fullGraph, exposures],
  );

  function selectFromGraph(key: string | null) {
    if (key === null) return;
    if (exposureKeys.has(key)) {
      setSelected(key);
      setGraphNote(null);
      document.getElementById(rowId(key))?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    } else {
      setGraphNote(`${labels.get(key) ?? key} bir ara fon: maruziyet tablosunda satırı yok.`);
    }
  }

  return (
    <div className="grid items-start gap-5 2xl:grid-cols-2">
      <section className="min-w-0">
        <h2 className="mb-2 text-sm font-semibold">Maruziyetler ({exposures.length})</h2>
        <div className="max-h-[720px] overflow-auto rounded-lg border border-zinc-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 border-b border-zinc-200 bg-zinc-50 text-xs text-zinc-500">
              <tr>
                <th className="px-3 py-2 font-medium">Ad</th>
                <th className="px-3 py-2 font-medium">Tür</th>
                <th className="px-3 py-2 font-medium">ISIN</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Para birimi</th>
                <th className="whitespace-nowrap px-3 py-2 text-right font-medium">Ağırlık (%)</th>
                <th className="w-32 px-3 py-2 font-medium">
                  <span className="sr-only">Ağırlık çubuğu</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {exposures.map((item) => {
                const open = selected === item.key;
                return (
                  <Fragment key={item.key}>
                    <tr
                      id={rowId(item.key)}
                      onClick={() => setSelected(open ? null : item.key)}
                      aria-expanded={open}
                      className={`cursor-pointer ${open ? "bg-sky-50" : "hover:bg-zinc-50"}`}
                    >
                      <td className="px-3 py-1.5 font-medium">
                        <span className="mr-1 inline-block w-3 text-zinc-400">{open ? "▾" : "▸"}</span>
                        {item.label}
                      </td>
                      <td className="px-3 py-1.5">
                        <span className="flex items-center gap-1 whitespace-nowrap">
                          {KIND_LABELS[item.kind] && <StatusBadge status={item.kind} label={KIND_LABELS[item.kind]} />}
                          <span className="text-xs text-zinc-600">{assetTypeLabel(item.asset_type)}</span>
                        </span>
                      </td>
                      <td className="px-3 py-1.5 font-mono text-xs">{item.isin ?? "—"}</td>
                      <td className="px-3 py-1.5 text-xs">{item.currency ?? "—"}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums" title={formatWeightPrecise(item.weight)}>
                        {formatWeight(item.weight)}
                      </td>
                      <td className="px-3 py-1.5">
                        <PercentBar
                          value={item.weight}
                          max={maxWeight}
                          tone={item.kind === "asset" ? "bg-sky-500" : item.kind === "unresolved" ? "bg-orange-400" : "bg-zinc-400"}
                        />
                      </td>
                    </tr>
                    {open && (
                      <tr className="bg-sky-50/60">
                        <td colSpan={6} className="px-3 pb-3 pt-1">
                          <p className="mb-1 text-xs text-zinc-500">Yollar ({item.paths.length})</p>
                          <ul className="space-y-1">
                            {item.paths.map((path) => (
                              <li key={path.path.join(">")} className="flex items-baseline justify-between gap-4 text-sm">
                                <span>{path.path.map((key) => labels.get(key) ?? key).join(" → ")}</span>
                                <span className="tabular-nums font-medium" title={formatWeightPrecise(path.weight)}>
                                  {formatWeight(path.weight)}
                                </span>
                              </li>
                            ))}
                          </ul>
                          {item.rows && item.rows.length > 0 && <SourceRows rows={item.rows} />}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="min-w-0">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold">Graf</h2>
          {graph && large && (
            <p className="flex items-baseline gap-2 text-xs text-zinc-600">
              <span>
                {fullGraph
                  ? `Tüm graf: ${graph.nodes.length} düğüm`
                  : `En büyük ${SUMMARY_TOP} maruziyetin yolları: ${shownGraph?.nodes.length ?? 0} / ${graph.nodes.length} düğüm`}
              </span>
              <button
                type="button"
                onClick={() => setFullGraph((value) => !value)}
                className="rounded-md border border-zinc-300 bg-white px-2 py-0.5 font-medium text-zinc-700 hover:bg-zinc-100"
              >
                {fullGraph ? "Özete dön" : "Tümünü göster"}
              </button>
            </p>
          )}
        </div>
        {graph && shownGraph ? (
          <>
            <ExposureGraph graph={shownGraph} exposures={exposures} selected={selected} onSelect={selectFromGraph} />
            <GraphLegend />
            {graphNote && <p className="mt-1 text-xs text-zinc-600">{graphNote}</p>}
          </>
        ) : (
          <GraphPlaceholder text="Graf verisi yok" />
        )}
      </section>
    </div>
  );
}

// The report rows a leaf was read from (#69): each opens on the review screen with its PDF page.
const ROWS_SHOWN = 12;

function SourceRows({ rows }: { rows: NonNullable<Exposure["rows"]> }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, ROWS_SHOWN);
  return (
    <div className="mt-2">
      <p className="mb-1 text-xs text-zinc-500">Kaynak satırlar ({rows.length})</p>
      <ul className="flex flex-wrap gap-1.5">
        {shown.map((row) => (
          <li key={`${row.extraction_run_id}:${row.row_no}`}>
            {row.document_id !== null ? (
              <Link
                href={`/documents/${row.document_id}?run=${row.extraction_run_id}&row=${row.row_no}`}
                className="inline-block rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-xs hover:border-sky-300 hover:bg-sky-50"
                title={`${row.fund_code} raporunun ${row.row_no}. satırı, sayfa ${row.page}: kendi fonunda ${formatWeightPrecise(row.weight)}`}
              >
                <span className="font-mono font-semibold">{row.fund_code}</span> · satır {row.row_no} · s. {row.page}
              </Link>
            ) : (
              <span className="text-xs text-zinc-500">
                {row.fund_code} · satır {row.row_no}
              </span>
            )}
          </li>
        ))}
        {!all && rows.length > ROWS_SHOWN && (
          <li>
            <button type="button" onClick={() => setAll(true)} className="text-xs text-sky-700 hover:underline">
              +{rows.length - ROWS_SHOWN} satır daha
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}

function rowId(key: string): string {
  return `exposure-${key.replace(/[^A-Za-z0-9_-]/g, "_")}`;
}

function GraphLegend() {
  const item = "inline-flex items-center gap-1";
  const box = "inline-block h-3 w-4 rounded-sm border-2";
  return (
    <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-600">
      <span className={item}>
        <span className={`${box} border-blue-700 bg-blue-200`} /> fon
      </span>
      <span className={item}>
        <span className={`${box} border-zinc-500 bg-zinc-200`} /> varlık (yaprak)
      </span>
      <span className={item}>
        <span className={`${box} border-dashed border-orange-600 bg-orange-200`} /> açılamayan fon
      </span>
      <span className={item}>
        <span className={`${box} border-dashed border-zinc-500 bg-zinc-100`} /> eşik altında fon
      </span>
    </p>
  );
}
