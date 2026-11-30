"use client";

// Run selector (SPEC-0004, REQ-24). The selected run is in the URL: ?run=<uuid>.
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import type { RunOut } from "@/lib/data/types";
import { formatDateTime } from "@/lib/format";

export function RunSelector({ runs, selected, baseHref }: { runs: RunOut[]; selected: string; baseHref: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <select
      aria-label="Çıkarım çalışması"
      value={selected}
      disabled={pending}
      onChange={(event) => {
        const url = new URL(baseHref, "http://local");
        url.searchParams.set("run", event.target.value);
        url.searchParams.delete("row");
        startTransition(() => router.push(`${url.pathname}${url.search}`, { scroll: false }));
      }}
      className="w-full rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm"
    >
      {runs.map((run, index) => (
        <option key={run.id} value={run.id}>
          {run.effective_status}
          {run.effective_status !== run.status ? " (incelendi)" : ""} · {run.model} · {formatDateTime(run.created_at)}
          {index === 0 ? " (en son)" : ""}
        </option>
      ))}
    </select>
  );
}
