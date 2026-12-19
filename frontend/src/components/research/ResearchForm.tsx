"use client";

// Start a research from a fund code (#89): KAP -> PDF -> extraction -> sub-funds, in the backend.
import { useActionState } from "react";

import { startResearchAction, type StartResearchState } from "@/app/research/actions";

type Props = {
  defaultCode?: string;
  /** Prefill the date: the research takes the root report closest to it. */
  defaultAsOf?: string;
};

export function ResearchForm({ defaultCode = "", defaultAsOf = "" }: Props) {
  const [state, action, pending] = useActionState<StartResearchState, FormData>(startResearchAction, {
    message: null,
  });

  return (
    <form action={action} className="space-y-1">
      <div className="flex flex-wrap items-end gap-2">
        <label className="space-y-1 text-sm">
          <span className="block font-medium">Fon kodu</span>
          <input
            name="code"
            defaultValue={defaultCode}
            placeholder="IRF"
            autoComplete="off"
            required
            pattern="[A-Za-z0-9]{2,6}"
            className="w-28 rounded-md border border-zinc-300 bg-white px-2 py-1.5 font-mono text-sm uppercase"
          />
        </label>
        <label className="space-y-1 text-sm">
          <span className="block font-medium">Tarih (isteğe bağlı)</span>
          <input
            type="date"
            name="as_of"
            defaultValue={defaultAsOf}
            className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm"
          />
        </label>
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-800 disabled:opacity-60"
        >
          {pending ? "Başlatılıyor…" : "KAP'tan araştır"}
        </button>
      </div>
      <p className="text-xs text-zinc-500">
        Raporu KAP&apos;ta bulur, indirir, çıkarır, doğrular ve alt fonlara iner. Tarih boşsa en yeni rapor.
      </p>
      {state.message && <p className="text-xs text-red-700">{state.message}</p>}
    </form>
  );
}
