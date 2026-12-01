// Fund exposure: choose a fund (SPEC-0004, REQ-29).
import Link from "next/link";

import { FundCodeForm } from "@/components/exposure/FundCodeForm";

// Funds in the corpus: IRF (the demo root) and GTM, ZPO (its overlap comparisons). FA and FC are
// test fixtures, not in the corpus.
const EXAMPLES = ["IRF", "GTM", "ZPO"];

export default function FundsPage() {
  return (
    <div className="max-w-xl space-y-4">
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
    </div>
  );
}
