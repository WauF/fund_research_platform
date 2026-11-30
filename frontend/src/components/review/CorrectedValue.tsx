// A field value with its latest correction: the new value, the old value struck through and
// the badge "düzeltildi" (SPEC-0004, REQ-27).
import { StatusBadge } from "@/components/StatusBadge";
import type { Correction, CorrectionField } from "@/lib/api/provisional";
import { formatFieldValue } from "@/lib/corrections";

export function CorrectedValue({
  field,
  value,
  correction,
  align = "end",
}: {
  field: CorrectionField;
  value: string | null;
  correction?: Correction;
  align?: "start" | "end";
}) {
  if (!correction) return <>{formatFieldValue(field, value)}</>;
  const alignment = align === "end" ? "items-end text-right" : "items-start text-left";
  return (
    <span className={`inline-flex flex-col gap-0.5 ${alignment}`} title={`Not: ${correction.note}`}>
      <span className="font-semibold text-sky-800">{formatFieldValue(field, correction.new_value)}</span>
      <s className="text-xs text-zinc-400">{formatFieldValue(field, correction.old_value)}</s>
      <StatusBadge status="corrected" label="düzeltildi" />
    </span>
  );
}
