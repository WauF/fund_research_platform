// Fund exposure: choose a fund, or research one from KAP (SPEC-0004, REQ-29; #89).
import Link from "next/link";
import { Suspense } from "react";

import { FundCodeForm } from "@/components/exposure/FundCodeForm";
import { ResearchForm } from "@/components/research/ResearchForm";
import { listResearch } from "@/lib/data";
import { formatDateTime } from "@/lib/format";
import { JOB_STATE_LABELS } from "@/lib/labels";

// Funds in the corpus: IRF (the demo root) and GTM, ZPO (its overlap comparisons). FA and FC are
// test fixtures, not in the corpus.
const EXAMPLES = ["IRF", "GTM", "ZPO"];

export default function FundsPage() {
  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Fon maruziyeti</h1>
        <p className="text-sm text-zinc-600">
          Bir fonun look-through sonucu: alt fonlar açıldıktan sonra gerçek varlıklara maruziyeti.
        </p>
      </div>
      <FundCodeForm />
      <div className="flex items-center gap-3 text-sm">
        <span className="text-zinc-600">Örnek:</span>
        {EXAMPLES.map((code) => (
          <Link
            key={code}
            href={`/funds/${code}`}
            className="rounded-md border border-zinc-300 bg-white px-3 py-1 font-mono hover:bg-zinc-100"
          >
            {code}
          </Link>
        ))}
      </div>

      <section className="space-y-3 border-t border-zinc-200 pt-5">
        <div>
          <h2 className="font-semibold">Yeni bir fonu araştır</h2>
          <p className="text-sm text-zinc-600">Veritabanında olmayan bir fon da olabilir; gerisini sistem yapar.</p>
        </div>
        <ResearchForm />
        <Suspense fallback={null}>
          <RecentResearch />
        </Suspense>
      </section>
    </div>
  );
}

async function RecentResearch() {
  const result = await listResearch(undefined, 8);
  if (!result.ok || result.data.length === 0) return null;
  return (
    <div className="space-y-1">
      <h3 className="text-sm font-medium text-zinc-700">Son araştırmalar</h3>
      <ul className="divide-y divide-zinc-100 rounded-lg border border-zinc-200 bg-white text-sm">
        {result.data.map((job) => (
          <li key={job.id}>
            <Link href={`/research/${job.id}`} className="flex items-center gap-3 px-3 py-2 hover:bg-zinc-50">
              <span className="w-14 font-mono font-semibold">{job.fund_code}</span>
              <span className="text-zinc-600">{JOB_STATE_LABELS[job.state] ?? job.state}</span>
              <span className="ml-auto text-xs text-zinc-500">{formatDateTime(job.created_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
