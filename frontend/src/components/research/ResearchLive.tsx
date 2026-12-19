"use client";

// A research job as it runs (#89): polls /api/research/{id} until the job ends, then shows every
// fund's outcome and why a fund isn't open. The page renders the first state on the server.
import Link from "next/link";
import { useEffect, useState } from "react";

import type { ResearchJob, ResearchStep } from "@/lib/data/types";
import { formatDate, formatDateTime, formatWeight } from "@/lib/format";
import {
  JOB_STATE_LABELS,
  RESEARCH_OUTCOME_LABELS,
  RESEARCH_OUTCOME_REASONS,
  RESEARCH_STAGE_LABELS,
} from "@/lib/labels";

const POLL_MS = 2000;
const OUTCOME_TONES: Record<string, string> = {
  ok: "bg-emerald-50 text-emerald-800 border-emerald-200",
  needs_review: "bg-amber-50 text-amber-900 border-amber-200",
  needs_llm: "bg-amber-50 text-amber-900 border-amber-200",
  needs_ocr: "bg-amber-50 text-amber-900 border-amber-200",
  no_report: "bg-zinc-100 text-zinc-700 border-zinc-200",
  failed: "bg-red-50 text-red-800 border-red-200",
  not_fetched: "bg-zinc-100 text-zinc-700 border-zinc-200",
};

function active(job: ResearchJob): boolean {
  return job.state === "queued" || job.state === "running";
}

export function ResearchLive({ initial }: { initial: ResearchJob }) {
  const [job, setJob] = useState(initial);
  const [pollError, setPollError] = useState<string | null>(null);

  useEffect(() => {
    if (!active(job)) return;
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`/api/research/${job.id}`, { cache: "no-store" });
        const body = await response.json();
        if (!response.ok) throw new Error(body.message ?? `HTTP ${response.status}`);
        setJob(body as ResearchJob);
        setPollError(null);
      } catch (error) {
        setPollError(error instanceof Error ? error.message : String(error));
        setJob({ ...job }); // try again after the next interval
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job]);

  const seen = [...new Set(job.progress.map((entry) => entry.fund_code))];
  const last = job.progress.at(-1);
  const result = job.result;
  const running = active(job);
  const asOf = result?.reference_date ? `as_of=${result.reference_date}` : "";
  const exposureHref = `/funds/${job.fund_code}${asOf ? `?${asOf}` : ""}`;
  // Flagged reports keep the reviewed view closed; the draft view shows them (decision 0017).
  const draftHref = `/funds/${job.fund_code}?${asOf ? `${asOf}&` : ""}unreviewed=1`;
  const needsReview = result?.steps.some((step) => step.outcome === "needs_review") ?? false;

  return (
    <div className="space-y-5">
      <section className="grid gap-4 rounded-lg border border-zinc-200 bg-white p-4 text-sm sm:grid-cols-4">
        <Field label="Durum" value={JOB_STATE_LABELS[job.state] ?? job.state} />
        <Field label="Başladı" value={formatDateTime(job.started_at ?? job.created_at)} />
        <Field label="Fon (görülen)" value={String(seen.length)} />
        <Field label="Referans tarihi" value={formatDate(result?.reference_date ?? null)} />
        {active(job) && last && (
          <p className="sm:col-span-4 text-zinc-600" aria-live="polite">
            <span className="font-mono font-semibold">{last.fund_code}</span>:{" "}
            {RESEARCH_STAGE_LABELS[last.stage] ?? last.stage}…
          </p>
        )}
        {job.state === "queued" && <p className="sm:col-span-4 text-zinc-600">Sırada bekliyor…</p>}
      </section>

      {pollError && <p className="text-xs text-amber-800">Durum alınamadı, tekrar deneniyor: {pollError}</p>}
      {job.error && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <p className="font-semibold">Araştırma tamamlanamadı</p>
          <p className="mt-1">{job.error}</p>
        </div>
      )}
      {result?.refused && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          KAP istekleri reddetti; sonraki fonlar getirilmedi: {result.refused}
        </div>
      )}

      {result && running && (
        <>
          <p className="text-sm text-zinc-600">
            Şu ana kadar {result.steps.length} fon; en ağır fondan başlayarak, her fon bitince eklenir.
          </p>
          <Steps steps={result.steps} />
        </>
      )}

      {result && !running && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              href={exposureHref}
              className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700"
            >
              Maruziyeti aç
            </Link>
            {needsReview && (
              <Link
                href={draftHref}
                className="rounded-md border border-amber-400 bg-amber-50 px-3 py-1.5 text-sm font-medium text-amber-900 hover:bg-amber-100"
                title="Karar 0017: inceleme bekleyen raporları da kullanan taslak görünüm"
              >
                Taslak görünüm (incelenmemişler dahil)
              </Link>
            )}
            <p className="text-xs text-zinc-500">
              Maruziyet yalnız incelenmiş ya da sorunsuz raporları kullanır; aşağıda açılmayanların nedeni yazıyor.
            </p>
          </div>
          <Steps steps={result.steps} />
          {Object.keys(result.below_cutoff).length > 0 && (
            <p className="text-xs text-zinc-500" title={Object.keys(result.below_cutoff).join(", ")}>
              {Object.keys(result.below_cutoff).length} fon %0,05 kesme eşiğinin altında kaldı; açılmadı (karar 0002).
            </p>
          )}
          <p className="text-xs text-zinc-500">KAP isteği: {result.requests}</p>
        </>
      )}

      {!result && seen.length > 0 && (
        <ul className="flex flex-wrap gap-2 text-xs">
          {seen.map((code) => (
            <li key={code} className="rounded border border-zinc-200 bg-white px-2 py-0.5 font-mono">
              {code}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-zinc-500">{label}</p>
      <p className="font-medium">{value}</p>
    </div>
  );
}

function Steps({ steps }: { steps: ResearchStep[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-zinc-200 text-xs text-zinc-500">
          <tr>
            <th className="px-3 py-2 font-medium">Fon</th>
            <th className="px-3 py-2 text-right font-medium">Kökteki payı</th>
            <th className="px-3 py-2 font-medium">Dönem</th>
            <th className="px-3 py-2 font-medium">Sonuç</th>
            <th className="px-3 py-2 font-medium">Neden / ayrıntı</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((step) => (
            <tr key={step.fund_code} className="border-b border-zinc-100 align-top last:border-0">
              <td className="px-3 py-2 font-mono font-semibold">{step.fund_code}</td>
              <td className="px-3 py-2 text-right tabular-nums">{formatWeight(step.weight)}</td>
              <td className="px-3 py-2">
                {step.kap_url ? (
                  <a href={step.kap_url} target="_blank" rel="noreferrer" className="hover:underline">
                    {formatDate(step.period_end)}
                  </a>
                ) : (
                  formatDate(step.period_end)
                )}
              </td>
              <td className="px-3 py-2">
                <span
                  className={`rounded border px-1.5 py-0.5 text-xs ${OUTCOME_TONES[step.outcome] ?? ""}`}
                  title={RESEARCH_OUTCOME_REASONS[step.outcome]}
                >
                  {RESEARCH_OUTCOME_LABELS[step.outcome] ?? step.outcome}
                </span>
                {step.new && <span className="ml-1 text-xs text-zinc-500">yeni</span>}
              </td>
              <td className="px-3 py-2 text-xs text-zinc-600">
                {step.outcome === "needs_review" && step.document_id ? (
                  <Link href={`/documents/${step.document_id}`} className="text-sky-700 hover:underline">
                    İnceleme ekranında aç
                  </Link>
                ) : step.outcome === "ok" ? null : (
                  <span>{RESEARCH_OUTCOME_REASONS[step.outcome]}</span>
                )}
                {step.detail && <p className="mt-0.5 break-words text-zinc-500">{step.detail}</p>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
