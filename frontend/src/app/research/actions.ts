"use server";

// Start a research from the screen (#89): check the input, ask the backend, open the job's page.
import { redirect } from "next/navigation";

import { ConfigError, isIsoDate, startResearch } from "@/lib/data";

export type StartResearchState = { message: string | null };

export async function startResearchAction(_: StartResearchState, form: FormData): Promise<StartResearchState> {
  const code = String(form.get("code") ?? "").trim().toUpperCase();
  const asOf = String(form.get("as_of") ?? "").trim();
  if (!/^[A-Z0-9]{2,6}$/.test(code)) return { message: "Fon kodu 2–6 harf veya rakam olmalı (örneğin IRF)." };
  if (asOf && !isIsoDate(asOf)) return { message: "Tarih YYYY-AA-GG biçiminde olmalı." };
  let jobId: number;
  try {
    const result = await startResearch(code, asOf || undefined);
    if (!result.ok) return { message: `Araştırma başlatılamadı: ${result.message}` };
    jobId = result.data.id;
  } catch (error) {
    if (error instanceof ConfigError) return { message: error.message };
    throw error;
  }
  redirect(`/research/${jobId}`);
}
