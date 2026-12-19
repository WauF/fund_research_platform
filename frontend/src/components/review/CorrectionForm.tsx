"use client";

// Correction form (SPEC-0004, REQ-28). The input is checked here first: an input that cannot be
// converted shows a Turkish error under the field and no call goes to the server.
import { useState, useTransition, type FormEvent } from "react";

import { saveCorrectionAction, type FieldErrors } from "@/app/documents/[id]/actions";
import type { CorrectionField } from "@/lib/data/types";
import { CORRECTION_FIELDS } from "@/lib/labels";
import { fpdSlip, validateCorrectionValue, weightBasisText } from "@/lib/corrections";
import type { Holding, ReportSummary } from "@/lib/data/types";
import { formatPercent } from "@/lib/format";
import { ASSET_TYPES, ASSET_TYPE_LABELS, CORRECTION_FIELD_LABELS } from "@/lib/labels";

import { ReviewerNameField, useReviewerName } from "./ReviewerName";

const HINTS: Record<CorrectionField, string> = {
  weight: "Yüzde, Türkçe biçimde: 10,59",
  value: "TL, Türkçe biçimde: 40.073.740,62",
  isin: "12 karakter: TRYAKPO00625",
  held_fund_code: "KAP fon kodu: BGP",
  asset_type: "",
};

function currentText(row: Holding, field: CorrectionField): string {
  const value = row[field];
  if (value === null || value === undefined) return "";
  if (field === "weight" || field === "value") {
    const options = { minimumFractionDigits: field === "value" ? 2 : 0, maximumFractionDigits: field === "value" ? 6 : 8 };
    const number = new Intl.NumberFormat("tr-TR", options);
    const shown = field === "weight" ? Number(value) * 100 : (value as Intl.StringNumericLiteral);
    return number.format(shown as number);
  }
  return value;
}

export function CorrectionForm({
  documentId,
  runId,
  row,
  summary,
}: {
  documentId: number;
  runId: string;
  row: Holding;
  summary: ReportSummary | null;
}) {
  const [field, setField] = useState<CorrectionField>("weight");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  // #71: did the extraction misread it, or does the PDF itself print a wrong value?
  const [outcome, setOutcome] = useState<"value_fixed" | "pdf_wrong">("value_fixed");
  const [createdBy] = useReviewerName();
  const [errors, setErrors] = useState<FieldErrors>({});
  // A weight that looks like the FPD one is saved only after a second click (see fpdSlip).
  const [fpdConfirmed, setFpdConfirmed] = useState(false);
  const basis = weightBasisText(row.weight_basis);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [pending, startTransition] = useTransition();

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setResult(null);
    const parsed = validateCorrectionValue(field, value);
    const nextErrors: FieldErrors = {
      value: parsed.ok ? undefined : parsed.error,
      note: note.trim().length < 3 ? "Not en az 3 karakter olmalı." : undefined,
      createdBy: createdBy.trim().length < 2 ? "Adınızı yazın (2–64 karakter)." : undefined,
    };
    if (field === "weight" && parsed.ok && row.weight_basis === "total" && !fpdConfirmed) {
      const slip = fpdSlip(parsed.value, row.value, summary?.portfolio_value, summary?.total_value);
      if (slip) {
        nextErrors.value =
          `${formatPercent(String(slip.fpd))} portföy değerine göre (FPD) ağırlık. Bu satırın ağırlığı fonun ` +
          `toplam değerine göre (FTD): değer / FTD = ${formatPercent(String(slip.ftd))}. ` +
          "Yine de kaydetmek için tekrar basın.";
        setFpdConfirmed(true);
      }
    }
    setErrors(nextErrors);
    if (nextErrors.value || nextErrors.note || nextErrors.createdBy) return;

    startTransition(async () => {
      const response = await saveCorrectionAction({
        documentId,
        runId,
        rowNo: row.row_no,
        field,
        value,
        note,
        createdBy,
        outcome,
      });
      if (response.ok) {
        setValue("");
        setFpdConfirmed(false);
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
    <form onSubmit={onSubmit} noValidate className="space-y-3 rounded-md border border-zinc-200 bg-zinc-50 p-3">
      <h3 className="text-sm font-semibold">Düzeltme yap</h3>
      <div>
        <label className="text-xs text-zinc-600" htmlFor="correction-field">
          Alan
        </label>
        <select
          id="correction-field"
          value={field}
          onChange={(event) => {
            const next = event.target.value as CorrectionField;
            setField(next);
            setFpdConfirmed(false);
            setValue(next === "asset_type" ? row.asset_type : "");
            setErrors({});
          }}
          className={input}
        >
          {CORRECTION_FIELDS.map((item) => (
            <option key={item} value={item}>
              {item === "weight" ? `Ağırlık (%, ${basis})` : CORRECTION_FIELD_LABELS[item]}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label className="text-xs text-zinc-600" htmlFor="correction-value">
          Yeni değer
        </label>
        {field === "asset_type" ? (
          <select
            id="correction-value"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            className={`${input} ${errors.value ? invalid : ""}`}
            aria-invalid={Boolean(errors.value)}
          >
            {ASSET_TYPES.map((item) => (
              <option key={item} value={item}>
                {ASSET_TYPE_LABELS[item]} ({item})
              </option>
            ))}
          </select>
        ) : (
          <input
            id="correction-value"
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              setFpdConfirmed(false);
            }}
            placeholder={currentText(row, field) || HINTS[field]}
            inputMode={field === "weight" || field === "value" ? "decimal" : "text"}
            className={`${input} ${errors.value ? invalid : ""}`}
            aria-invalid={Boolean(errors.value)}
            aria-describedby="correction-value-help"
          />
        )}
        {errors.value ? (
          <p id="correction-value-help" className="mt-1 text-xs text-red-700">
            {errors.value}
          </p>
        ) : (
          HINTS[field] && (
            <p id="correction-value-help" className="mt-1 text-xs text-zinc-500">
              {field === "weight"
                ? `${HINTS.weight}. ${basis[0].toUpperCase()}${basis.slice(1)}; şu an saklanan: ${currentText(row, "weight") || "—"} %.`
                : HINTS[field]}
            </p>
          )
        )}
      </div>
      <div>
        <label className="text-xs text-zinc-600" htmlFor="correction-note">
          Not
        </label>
        <textarea
          id="correction-note"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          rows={2}
          placeholder="Neden düzeltildi? Örneğin: PDF'te 10,60 yazıyor."
          className={`${input} ${errors.note ? invalid : ""}`}
          aria-invalid={Boolean(errors.note)}
        />
        {errors.note && <p className="mt-1 text-xs text-red-700">{errors.note}</p>}
      </div>
      <fieldset className="space-y-1 text-sm">
        <legend className="text-xs text-zinc-600">Ne bulundu?</legend>
        <label className="flex items-center gap-2">
          <input type="radio" name="correction-outcome" checked={outcome === "value_fixed"} onChange={() => setOutcome("value_fixed")} />
          Değer yanlış okunmuş; PDF&apos;teki doğru değeri yazdım
        </label>
        <label className="flex items-center gap-2">
          <input type="radio" name="correction-outcome" checked={outcome === "pdf_wrong"} onChange={() => setOutcome("pdf_wrong")} />
          PDF&apos;in kendisi yanlış (KAP baskı hatası); olması gereken değeri yazdım
        </label>
      </fieldset>
      <ReviewerNameField id="correction-created-by" error={errors.createdBy} className={input} invalidClassName={invalid} />
      <p className="text-xs text-zinc-500">
        Düzeltilen değer kendi kontrolünden yeniden geçer; tutmazsa satır yine incelemede kalır. Satırın diğer sorunları ayrıca çözülmeli.
      </p>
      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700 disabled:opacity-50"
        >
          {pending ? "Kaydediliyor…" : "Düzeltmeyi kaydet"}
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
