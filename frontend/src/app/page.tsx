// Screen 1: documents (SPEC-0004, REQ-21 to REQ-23).
import Link from "next/link";
import { Suspense } from "react";

import { DataError, Notice } from "@/components/Notice";
import { StatusBadge } from "@/components/StatusBadge";
import { UploadForm } from "@/components/UploadForm";
import { listDocuments, listRuns, type DocumentOut, type Result, type RunOut } from "@/lib/data";
import { formatDate } from "@/lib/format";

const PAGE_SIZE = 50;

export default function DocumentsPage({ searchParams }: PageProps<"/">) {
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold">Dokümanlar</h1>
          <p className="text-sm text-zinc-600">Yüklenen KAP raporları ve son çıkarımlarının durumu.</p>
        </div>
        <UploadForm />
      </div>
      <Suspense fallback={<p className="text-sm text-zinc-500">Dokümanlar yükleniyor…</p>}>
        <DocumentTable searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function parseOffset(value: string | string[] | undefined): number {
  const number = Number(Array.isArray(value) ? value[0] : value);
  return Number.isInteger(number) && number > 0 ? number : 0;
}

async function DocumentTable({ searchParams }: { searchParams: PageProps<"/">["searchParams"] }) {
  const offset = parseOffset((await searchParams).offset);
  const page = await listDocuments(PAGE_SIZE, offset);
  if (!page.ok) return <DataError what="Dokümanlar" message={page.message} />;

  const { items, total } = page.data;
  if (total === 0) return <Notice title="Henüz doküman yok">Bir KAP raporu (PDF) yükleyerek başlayın.</Notice>;

  const runs = await Promise.all(items.map((item) => listRuns(item.id)));

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-zinc-200 bg-zinc-50 text-xs uppercase tracking-wide text-zinc-500">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Dosya adı</th>
              <th className="px-3 py-2">Yükleme tarihi</th>
              <th className="px-3 py-2">Son çıkarım</th>
              <th className="px-3 py-2">Model</th>
              <th className="px-3 py-2 text-right">Satır</th>
              <th className="px-3 py-2 text-right">Sorun</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {items.map((document, index) => (
              <DocumentRow key={document.id} document={document} runs={runs[index]} />
            ))}
          </tbody>
        </table>
      </div>
      <Paging offset={offset} total={total} shown={items.length} />
    </div>
  );
}

function DocumentRow({ document, runs }: { document: DocumentOut; runs: Result<RunOut[]> }) {
  const href = `/documents/${document.id}`;
  const cell = "px-3 py-2";
  const link = (content: React.ReactNode, className = "") => (
    <Link href={href} className={`block ${className}`}>
      {content}
    </Link>
  );
  let runCells: React.ReactNode;
  if (!runs.ok) {
    runCells = (
      <td colSpan={4} className={`${cell} text-red-700`}>
        Çıkarımlar alınamadı: {runs.message}
      </td>
    );
  } else if (runs.data.length === 0) {
    runCells = (
      <td colSpan={4} className={`${cell} text-zinc-500`}>
        {link("Çıkarım yok")}
      </td>
    );
  } else {
    const latest = runs.data[0];
    runCells = (
      <>
        <td className={cell}>
          {link(
            <StatusBadge
              status={latest.effective_status}
              label={latest.effective_status !== latest.status ? `${latest.effective_status} (incelendi)` : undefined}
            />,
          )}
        </td>
        <td className={`${cell} font-mono text-xs`}>{link(latest.model)}</td>
        <td className={`${cell} text-right tabular-nums`}>{link(latest.holding_count)}</td>
        <td className={`${cell} text-right tabular-nums`}>
          {link(
            latest.issues.length,
            latest.issues.length === 0
              ? ""
              : latest.effective_status === "ok"
                ? "text-zinc-400"
                : "font-semibold text-amber-700",
          )}
        </td>
      </>
    );
  }
  return (
    <tr className="hover:bg-zinc-50">
      <td className={`${cell} tabular-nums text-zinc-500`}>{link(document.id)}</td>
      <td className={`${cell} font-medium`}>{link(document.original_filename, "text-sky-700 hover:underline")}</td>
      <td className={`${cell} tabular-nums`}>{link(formatDate(document.created_at))}</td>
      {runCells}
    </tr>
  );
}

function Paging({ offset, total, shown }: { offset: number; total: number; shown: number }) {
  if (total <= PAGE_SIZE) return null;
  const previous = Math.max(0, offset - PAGE_SIZE);
  const next = offset + PAGE_SIZE;
  const button = "rounded-md border border-zinc-300 bg-white px-3 py-1 text-sm hover:bg-zinc-100";
  const disabled = "rounded-md border border-zinc-200 px-3 py-1 text-sm text-zinc-400";
  return (
    <div className="flex items-center gap-3 text-sm">
      {offset > 0 ? (
        <Link className={button} href={previous === 0 ? "/" : `/?offset=${previous}`}>
          ← Önceki
        </Link>
      ) : (
        <span className={disabled}>← Önceki</span>
      )}
      <span className="text-zinc-600">
        {offset + 1}–{offset + shown} / {total}
      </span>
      {next < total ? (
        <Link className={button} href={`/?offset=${next}`}>
          Sonraki →
        </Link>
      ) : (
        <span className={disabled}>Sonraki →</span>
      )}
    </div>
  );
}
