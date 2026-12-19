// A fund's saved results (#93): pick two and compare them.
import Link from "next/link";

import { DataError, Notice } from "@/components/Notice";
import { listSnapshots } from "@/lib/data";
import { formatDate, formatDateTime, formatPercent } from "@/lib/format";
import { firstParam } from "@/lib/url";

export default async function SnapshotsPage({ params, searchParams }: PageProps<"/funds/[code]/snapshots">) {
  const code = decodeURIComponent((await params).code).trim().toUpperCase();
  const saved = firstParam((await searchParams).saved);
  const result = await listSnapshots(code);
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href="/funds" className="hover:underline">
        Fon maruziyeti
      </Link>{" "}
      /{" "}
      <Link href={`/funds/${code}`} className="hover:underline">
        {code}
      </Link>{" "}
      / snapshot&apos;lar
    </p>
  );
  if (!result.ok) {
    return (
      <div className="space-y-4">
        {back}
        <DataError what="Snapshot'lar" message={result.message} />
      </div>
    );
  }
  const items = result.data;
  return (
    <div className="max-w-4xl space-y-4">
      <div>
        {back}
        <h1 className="text-xl font-semibold">
          <span className="font-mono">{code}</span> snapshot&apos;ları
        </h1>
        <p className="text-sm text-zinc-600">
          Her snapshot sonucu, kullandığı run&apos;lar, inceleme kararları, KAP kaynakları ve kod sürümüyle birlikte
          değişmeden saklar. İkisini seçip karşılaştırın.
        </p>
      </div>
      {saved && <Notice tone="info" title="Snapshot kaydedildi" />}
      {items.length === 0 ? (
        <Notice title="Henüz snapshot yok">Fonun maruziyet ekranında &quot;Snapshot al&quot; ile kaydedin.</Notice>
      ) : (
        <form action={`/funds/${code}/snapshots/compare`} method="get" className="space-y-3">
          <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-zinc-200 text-xs text-zinc-500">
                <tr>
                  <th className="px-3 py-2 font-medium">Önce</th>
                  <th className="px-3 py-2 font-medium">Sonra</th>
                  <th className="px-3 py-2 font-medium">Alındı</th>
                  <th className="px-3 py-2 font-medium">Not</th>
                  <th className="px-3 py-2 font-medium">Referans</th>
                  <th className="px-3 py-2 text-right font-medium">Kapsama</th>
                  <th className="px-3 py-2 font-medium">Kod</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {items.map((item, index) => (
                  <tr key={item.id} className={item.id === saved ? "bg-sky-50" : undefined}>
                    <td className="px-3 py-2">
                      <input type="radio" name="a" value={item.id} defaultChecked={index === 1} aria-label="Önce" />
                    </td>
                    <td className="px-3 py-2">
                      <input type="radio" name="b" value={item.id} defaultChecked={index === 0} aria-label="Sonra" />
                    </td>
                    <td className="px-3 py-2 tabular-nums">{formatDateTime(item.created_at)}</td>
                    <td className="px-3 py-2">
                      {item.note} <span className="text-xs text-zinc-500">· {item.created_by}</span>
                    </td>
                    <td className="px-3 py-2 tabular-nums">{formatDate(item.reference_date)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatPercent(item.coverage)}</td>
                    <td className="px-3 py-2 font-mono text-xs">{item.code_version}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length > 1 && (
            <button className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700">
              Karşılaştır
            </button>
          )}
        </form>
      )}
    </div>
  );
}
