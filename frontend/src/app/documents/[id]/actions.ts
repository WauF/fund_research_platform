"use server";

// Server Action of the correction form (SPEC-0004, REQ-28). It checks the input again on the
// server, saves the correction and refreshes the page without a full reload.
import { refresh } from "next/cache";

import { CORRECTION_FIELDS, type CorrectionField } from "@/lib/api/provisional";
import { ConfigError, saveCorrection } from "@/lib/data";
import { validateCorrectionValue } from "@/lib/corrections";

export type SaveCorrectionRequest = {
  documentId: number;
  runId: string;
  rowNo: number;
  field: string;
  /** The text that the user wrote, in Turkish format. */
  value: string;
  note: string;
};

export type SaveCorrectionState =
  | { ok: true; message: string }
  | { ok: false; message: string; fieldErrors?: { value?: string; note?: string } };

export async function saveCorrectionAction(request: SaveCorrectionRequest): Promise<SaveCorrectionState> {
  const { documentId, runId, rowNo } = request;
  if (!Number.isInteger(documentId) || !Number.isInteger(rowNo) || typeof runId !== "string" || runId === "") {
    return { ok: false, message: "Geçersiz satır." };
  }
  if (!(CORRECTION_FIELDS as readonly string[]).includes(request.field)) {
    return { ok: false, message: "Geçersiz alan." };
  }
  const field = request.field as CorrectionField;
  const parsed = validateCorrectionValue(field, String(request.value ?? ""));
  const note = String(request.note ?? "").trim();
  const noteError = note.length < 3 ? "Not en az 3 karakter olmalı." : undefined;
  if (!parsed.ok || noteError) {
    return {
      ok: false,
      message: "Girdiyi düzeltin.",
      fieldErrors: { value: parsed.ok ? undefined : parsed.error, note: noteError },
    };
  }

  try {
    const result = await saveCorrection(documentId, runId, rowNo, { field, value: parsed.value, note });
    if (!result.ok) return { ok: false, message: `Düzeltme kaydedilemedi: ${result.message}` };
  } catch (error) {
    if (error instanceof ConfigError) return { ok: false, message: error.message };
    throw error;
  }
  refresh();
  return { ok: true, message: "Düzeltme kaydedildi." };
}
