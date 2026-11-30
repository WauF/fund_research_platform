"use client";

// The PDF page of a row (SPEC-0004, REQ-10, REQ-28). The browser reads the PDF from the Next.js
// route handler, never from the backend. If the PDF is not available, the reason and the quote show.
import { useEffect, useState } from "react";

type Probe = { src: string; state: "ok" } | { src: string; state: "missing"; reason: string };

export function PdfViewer({ documentId, page, quote }: { documentId: number; page: number; quote: string }) {
  const src = `/api/documents/${documentId}/pdf`;
  const [probe, setProbe] = useState<Probe | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(src, { signal: controller.signal })
      .then(async (response) => {
        if (response.ok) {
          // Only the status is necessary here; the iframe loads the file.
          await response.body?.cancel();
          setProbe({ src, state: "ok" });
        } else {
          setProbe({ src, state: "missing", reason: (await response.text()) || `HTTP ${response.status}` });
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setProbe({ src, state: "missing", reason: error instanceof Error ? error.message : String(error) });
      });
    return () => controller.abort();
  }, [src]);

  const current = probe?.src === src ? probe : null;
  if (!current) {
    return <div className="flex h-24 items-center justify-center rounded-md border border-dashed border-zinc-300 text-sm text-zinc-500">PDF yükleniyor…</div>;
  }
  if (current.state === "missing") {
    return (
      <div role="status" className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
        <p className="font-semibold">PDF gösterilemiyor</p>
        <p className="mt-1">Neden: {current.reason}</p>
        <p className="mt-2 text-xs">Satırın PDF&apos;teki metni:</p>
        <pre className="mt-1 whitespace-pre-wrap break-words font-mono text-xs">{quote}</pre>
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <iframe
        key={page}
        title={`PDF, sayfa ${page}`}
        src={`${src}#page=${page}`}
        className="h-[640px] w-full rounded-md border border-zinc-200"
      />
      <a href={`${src}#page=${page}`} target="_blank" rel="noreferrer" className="text-xs text-sky-700 hover:underline">
        PDF&apos;i yeni sekmede aç (sayfa {page})
      </a>
    </div>
  );
}
