// Two saved results side by side (#93): what changed in the inputs, and in the exposures.
import Link from "next/link";

import { DataError, Notice } from "@/components/Notice";
import { getSnapshot, type Snapshot } from "@/lib/data";
import { formatDate, formatDateTime, formatPercent, formatWeight } from "@/lib/format";
import { firstParam } from "@/lib/url";

const CHANGE_FLOOR = 1e-9;

export default async function ComparePage({ params, searchParams }: PageProps<"/funds/[code]/snapshots/compare">) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const search = await searchParams;
  const ids = [firstParam(search.a), firstParam(search.b)];
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href={`/funds/${code}`} className="hover:underline">
        {code}
      </Link>{" "}
      /{" "}
      <Link href={`/funds/${code}/snapshots`} className="hover:underline">
        snapshot&apos;lar
      </Link>{" "}
      / karşılaştırma
    </p>
  );
  if (!ids[0] || !ids[1]) {
    return (
      <div className="space-y-4">
        {back}
        <Notice tone="warning" title="İki snapshot seçin" />
      </div>
    );
  }
  const [a, b] = await Promise.all(ids.map((id) => getSnapshot(code, id!)));
  if (!a.ok || !b.ok) {
    const failed = !a.ok ? a : (b as Extract<typeof b, { ok: false }>);
    return (
      <div className="space-y-4">
        {back}
        <DataError what="Snapshot" message={failed.ok ? "" : failed.message} />
      </div>
    );
  }
  const before = a.data;
  const after = b.data;
  return (
    <div className="space-y-5">
      <div>
        {back}
        <h1 className="text-xl font-semibold">
          <span className="font-mono">{code}</span>: önce ve sonra
        </h1>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Header label="Önce" snapshot={before} />
        <Header label="Sonra" snapshot={after} />
      </div>
      <Inputs before={before} after={after} />
      <Exposures before={before} after={after} />
    </div>
  );
}

function Header({ label, snapshot }: { label: string; snapshot: Snapshot }) {
  const hhi = snapshot.result.analytics.hhi;
  return (
    <section className="space-y-1 rounded-lg border border-zinc-200 bg-white p-4 text-sm">
      <p className="text-xs font-semibold uppercase text-zinc-500">{label}</p>
      <p className="font-medium">{snapshot.note}</p>
      <p className="text-xs text-zinc-500">
        {formatDateTime(snapshot.created_at)} · {snapshot.created_by} · kod {snapshot.code_version}
      </p>
      <dl className="mt-2 grid grid-cols-2 gap-2">
        <Field label="Referans tarihi" value={formatDate(snapshot.reference_date)} />
        <Field label="Kapsama" value={formatPercent(snapshot.coverage)} />
        <Field label="Toplam" value={formatPercent(snapshot.total)} />
        <Field label="HHI (etkin)" value={new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 }).format(hhi.lookthrough * 10_000)} />
      </dl>
    </section>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-zinc-500">{label}</dt>
      <dd className="font-medium tabular-nums">{value}</dd>
    </div>
  );
}

function Inputs({ before, after }: { before: Snapshot; after: Snapshot }) {
  const old = new Map(before.runs.map((run) => [run.fund_code, run]));
  const changes = after.runs.flatMap((run) => {
    const was = old.get(run.fund_code);
    const known = new Set((was?.decisions ?? []).map((decision) => decision.id));
    const added = run.decisions.filter((decision) => !known.has(decision.id));
    const otherRun = was && was.extraction_run_id !== run.extraction_run_id;
    if (!was || otherRun || added.length > 0) return [{ run, was, added, otherRun }];
    return [];
  });
  const gone = before.runs.filter((run) => !after.runs.some((other) => other.fund_code === run.fund_code));
  return (
    <section className="space-y-2">
      <h2 className="font-semibold">Girdilerde ne değişti</h2>
      {changes.length === 0 && gone.length === 0 ? (
        <p className="text-sm text-zinc-600">Aynı run&apos;lar, aynı inceleme kararları.</p>
      ) : (
        <ul className="space-y-2 text-sm">
          {changes.map(({ run, was, added, otherRun }) => (
            <li key={run.fund_code} className="rounded-md border border-zinc-200 bg-white px-3 py-2">
              <span className="font-mono font-semibold">{run.fund_code}</span>{" "}
              {!was && <span>yeni açıldı ({formatDate(run.period_end)})</span>}
              {otherRun && (
                <span>
                  başka bir rapor/run: {formatDate(was?.period_end ?? null)} → {formatDate(run.period_end)}
                </span>
              )}
              {added.map((decision) => (
                <p key={decision.id} className="text-zinc-700">
                  {decision.field ? `${decision.field} ${decision.old_value ?? "—"} → ${decision.new_value}` : "inceleme notu"}
                  {decision.row_no !== null && ` (satır ${decision.row_no})`}: {decision.note}{" "}
                  <span className="text-xs text-zinc-500">· {decision.created_by}</span>
                </p>
              ))}
            </li>
          ))}
          {gone.map((run) => (
            <li key={run.fund_code} className="rounded-md border border-zinc-200 bg-white px-3 py-2">
              <span className="font-mono font-semibold">{run.fund_code}</span> artık açılmıyor
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Exposures({ before, after }: { before: Snapshot; after: Snapshot }) {
  const was = new Map(before.result.exposures.map((row) => [row.key, row]));
  const now = new Map(after.result.exposures.map((row) => [row.key, row]));
  const keys = [...new Set([...was.keys(), ...now.keys()])];
  const rows = keys
    .map((key) => {
      const a = was.get(key)?.weight ?? 0;
      const b = now.get(key)?.weight ?? 0;
      return { key, label: (now.get(key) ?? was.get(key))!.label, a, b, change: b - a };
    })
    .filter((row) => Math.abs(row.change) > CHANGE_FLOOR)
    .sort((x, y) => Math.abs(y.change) - Math.abs(x.change));
  return (
    <section className="space-y-2">
      <h2 className="font-semibold">Değişen maruziyetler ({rows.length})</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-zinc-600">Hiçbir maruziyet değişmedi.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-zinc-200 text-xs text-zinc-500">
              <tr>
                <th className="px-3 py-2 font-medium">Varlık</th>
                <th className="px-3 py-2 text-right font-medium">Önce</th>
                <th className="px-3 py-2 text-right font-medium">Sonra</th>
                <th className="px-3 py-2 text-right font-medium">Fark</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {rows.map((row) => (
                <tr key={row.key}>
                  <td className="px-3 py-1.5">{row.label}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{formatWeight(row.a)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{formatWeight(row.b)}</td>
                  <td className={`px-3 py-1.5 text-right tabular-nums ${row.change > 0 ? "text-rose-700" : "text-emerald-700"}`}>
                    {row.change > 0 ? "+" : ""}
                    {formatWeight(row.change)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
