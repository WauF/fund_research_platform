"use server";

// Save the exposure result as it is now (#93), then open the fund's snapshot list.
import { redirect } from "next/navigation";

import { ConfigError, isIsoDate, saveSnapshot } from "@/lib/data";

export type SaveSnapshotState = { message: string | null };

export async function saveSnapshotAction(_: SaveSnapshotState, form: FormData): Promise<SaveSnapshotState> {
  const code = String(form.get("code") ?? "").trim().toUpperCase();
  const note = String(form.get("note") ?? "").trim();
  const createdBy = String(form.get("created_by") ?? "").trim();
  const asOf = String(form.get("as_of") ?? "").trim();
  if (!/^[A-Z0-9]{2,6}$/.test(code)) return { message: "Geçersiz fon kodu." };
  if (note.length < 3) return { message: "Not en az 3 karakter olmalı (neden saklanıyor?)." };
  if (createdBy.length < 2 || createdBy.length > 64) return { message: "Adınızı yazın (2–64 karakter)." };
  let id: string;
  try {
    const result = await saveSnapshot(code, {
      note,
      created_by: createdBy,
      as_of: asOf && isIsoDate(asOf) ? asOf : null,
      cutoff: 0.0005,
    });
    if (!result.ok) return { message: `Snapshot kaydedilemedi: ${result.message}` };
    id = result.data.id;
  } catch (error) {
    if (error instanceof ConfigError) return { message: error.message };
    throw error;
  }
  redirect(`/funds/${code}/snapshots?saved=${encodeURIComponent(id)}`);
}
