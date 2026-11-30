"use server";

// Server Actions of the review screen (SPEC-0004, REQ-28; #33): a field correction, or a
// resolution that marks a row's or the report's issues as reviewed without changing a value.
// They check the input again on the server, save it and refresh the page without a full reload.
import { refresh } from "next/cache";

import { ConfigError, saveCorrection, saveResolution, type Result } from "@/lib/data";
import type { Correction, CorrectionField } from "@/lib/data/types";
import { validateCorrectionValue } from "@/lib/corrections";
import { CORRECTION_FIELDS } from "@/lib/labels";

type Review = {
  documentId: number;
  runId: string;
  note: string;
  /** The reviewer's name: a decision without a reviewer isn't a review (#33). */
  createdBy: string;
};

export type SaveCorrectionRequest = Review & {
  rowNo: number;
  field: string;
  /** The text that the user wrote, in Turkish format. */
  value: string;
};

export type SaveResolutionRequest = Review & {
  /** null: the report as a whole (its report-level issues). */
  rowNo: number | null;
};

export type FieldErrors = { value?: string; note?: string; createdBy?: string };

export type SaveCorrectionState =
  | { ok: true; message: string }
  | { ok: false; message: string; fieldErrors?: FieldErrors };

function checkReview(request: Review): { note: string; createdBy: string; errors: FieldErrors } {
  const note = String(request.note ?? "").trim();
  const createdBy = String(request.createdBy ?? "").trim();
  return {
    note,
    createdBy,
    errors: {
      note: note.length < 3 ? "Not en az 3 karakter olmalı." : undefined,
      createdBy:
        createdBy.length < 2 || createdBy.length > 64 ? "Adınızı yazın (2–64 karakter)." : undefined,
    },
  };
}

function validRun(documentId: number, runId: string): boolean {
  return Number.isInteger(documentId) && typeof runId === "string" && runId !== "";
}

async function save(call: () => Promise<Result<Correction>>, what: string): Promise<SaveCorrectionState> {
  try {
    const result = await call();
    if (!result.ok) return { ok: false, message: `${what} kaydedilemedi: ${result.message}` };
  } catch (error) {
    if (error instanceof ConfigError) return { ok: false, message: error.message };
    throw error;
  }
  refresh();
  return { ok: true, message: `${what} kaydedildi.` };
}

export async function saveCorrectionAction(request: SaveCorrectionRequest): Promise<SaveCorrectionState> {
  const { documentId, runId, rowNo } = request;
  if (!validRun(documentId, runId) || !Number.isInteger(rowNo)) {
    return { ok: false, message: "Geçersiz satır." };
  }
  if (!(CORRECTION_FIELDS as readonly string[]).includes(request.field)) {
    return { ok: false, message: "Geçersiz alan." };
  }
  const field = request.field as CorrectionField;
  const parsed = validateCorrectionValue(field, String(request.value ?? ""));
  const { note, createdBy, errors } = checkReview(request);
  if (!parsed.ok || errors.note || errors.createdBy) {
    return {
      ok: false,
      message: "Girdiyi düzeltin.",
      fieldErrors: { ...errors, value: parsed.ok ? undefined : parsed.error },
    };
  }
  const input = { field, value: parsed.value, note, created_by: createdBy };
  return save(() => saveCorrection(documentId, runId, rowNo, input), "Düzeltme");
}

export async function saveResolutionAction(request: SaveResolutionRequest): Promise<SaveCorrectionState> {
  const { documentId, runId, rowNo } = request;
  if (!validRun(documentId, runId) || (rowNo !== null && !Number.isInteger(rowNo))) {
    return { ok: false, message: "Geçersiz satır." };
  }
  const { note, createdBy, errors } = checkReview(request);
  if (errors.note || errors.createdBy) return { ok: false, message: "Girdiyi düzeltin.", fieldErrors: errors };
  const input = { note, created_by: createdBy };
  return save(() => saveResolution(documentId, runId, rowNo, input), "Çözüm");
}
