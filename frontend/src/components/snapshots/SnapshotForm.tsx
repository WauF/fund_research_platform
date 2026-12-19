"use client";

// Keep the result on screen as a snapshot (#93): a note says why, the reviewer's name says who.
import { useActionState, useState } from "react";

import { saveSnapshotAction, type SaveSnapshotState } from "@/app/funds/[code]/snapshots/actions";
import { useReviewerName } from "@/components/review/ReviewerName";

export function SnapshotForm({ code, asOf }: { code: string; asOf: string | null }) {
  const [state, action, pending] = useActionState<SaveSnapshotState, FormData>(saveSnapshotAction, { message: null });
  const [createdBy, setCreatedBy] = useReviewerName();
  const [open, setOpen] = useState(false);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm hover:bg-zinc-100"
        title="Bu sonucu, kullandığı run'lar, kararlar ve kaynaklarla birlikte değişmez bir kopya olarak sakla."
      >
        Snapshot al
      </button>
    );
  }
  return (
    <form action={action} className="flex flex-wrap items-center gap-2 rounded-md border border-zinc-200 bg-white p-2">
      <input type="hidden" name="code" value={code} />
      <input type="hidden" name="as_of" value={asOf ?? ""} />
      <input
        name="note"
        required
        minLength={3}
        autoFocus
        placeholder="Neden? Örn. TPC 6 düzeltilmeden önce"
        className="w-64 rounded-md border border-zinc-300 px-2 py-1 text-sm"
      />
      <input
        name="created_by"
        value={createdBy}
        onChange={(event) => setCreatedBy(event.target.value)}
        placeholder="Adınız"
        className="w-32 rounded-md border border-zinc-300 px-2 py-1 text-sm"
      />
      <button disabled={pending} className="rounded-md bg-zinc-900 px-3 py-1 text-sm text-white hover:bg-zinc-700 disabled:opacity-60">
        {pending ? "Kaydediliyor…" : "Kaydet"}
      </button>
      <button type="button" onClick={() => setOpen(false)} className="text-sm text-zinc-600 hover:underline">
        Vazgeç
      </button>
      {state.message && <p className="basis-full text-xs text-red-700">{state.message}</p>}
    </form>
  );
}
