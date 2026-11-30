"use client";

// "Resolve with a note" (#33): the reviewer checked the PDF and the stored record is right (for
// example KAP's own misprint, BGP 263 and TPC 6), so the issue is marked reviewed and no value
// changes. rowNo null resolves the report's report-level issues (ZBJ, EIB).
import { useState, useTransition, type FormEvent } from "react";

import { saveResolutionAction, type FieldErrors } from "@/app/documents/[id]/actions";

import { ReviewerNameField, useReviewerName } from "./ReviewerName";

export function ResolveForm({
  documentId,
  runId,
  rowNo,
}: {
  documentId: number;
  runId: string;
  rowNo: number | null;
}) {
  const [note, setNote] = useState("");
  const [createdBy] = useReviewerName();
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [pending, startTransition] = useTransition();
  const scope = rowNo === null ? "report" : `row-${rowNo}`;
  const what = rowNo === null ? "Rapor düzeyindeki sorunları" : "Bu satırın sorunlarını";

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setResult(null);
    const nextErrors: FieldErrors = {
      note: note.trim().length < 3 ? "Not en az 3 karakter olmalı." : undefined,
      createdBy: createdBy.trim().length < 2 ? "Adınızı yazın (2–64 karakter)." : undefined,
    };
    setErrors(nextErrors);
    if (nextErrors.note || nextErrors.createdBy) return;

    startTransition(async () => {
      const response = await saveResolutionAction({ documentId, runId, rowNo, note, createdBy });
      if (response.ok) {
        setNote("");
        setErrors({});
      } else if (response.fieldErrors) {
        setErrors(response.fieldErrors);
      }
      setResult({ ok: response.ok, message: response.message });
    });
  }

  const input = "w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  const invalid = "border-red-400 ring-1 ring-red-300";

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3 rounded-md border border-amber-200 bg-amber-50/50 p-3">
      <div>
        <h3 className="text-sm font-semibold">Not yazarak çöz</h3>
        <p className="text-xs text-zinc-600">
          {what} incelendi olarak işaretler; hiçbir değer değişmez. Saklanan değer PDF&apos;le tutarlıysa (örneğin
          KAP&apos;ın baskı hatası) bunu kullanın, yanlış bir değer için yukarıdaki düzeltmeyi kullanın.
        </p>
      </div>
      <div>
        <label className="text-xs text-zinc-600" htmlFor={`resolve-note-${scope}`}>
          Not (zorunlu)
        </label>
        <textarea
          id={`resolve-note-${scope}`}
          value={note}
          onChange={(event) => setNote(event.target.value)}
          rows={2}
          placeholder="Ne kontrol edildi? Örneğin: KAP basım hatası, saklanan FTD değerle tutarlı."
          className={`${input} ${errors.note ? invalid : ""}`}
          aria-invalid={Boolean(errors.note)}
        />
        {errors.note && <p className="mt-1 text-xs text-red-700">{errors.note}</p>}
      </div>
      <ReviewerNameField id={`resolve-created-by-${scope}`} error={errors.createdBy} className={input} invalidClassName={invalid} />
      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-amber-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-600 disabled:opacity-50"
        >
          {pending ? "Kaydediliyor…" : "İncelendi olarak işaretle"}
        </button>
        {result && (
          <p role={result.ok ? "status" : "alert"} className={`text-sm ${result.ok ? "text-emerald-700" : "text-red-700"}`}>
            {result.message}
          </p>
        )}
      </div>
    </form>
  );
}
