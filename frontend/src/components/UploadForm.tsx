"use client";

// Upload of one PDF (SPEC-0004, REQ-22). The browser posts to the Next.js route handler
// /api/documents; the Next.js server calls the backend.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

type Outcome =
  | { kind: "done"; created: boolean; id: number; filename: string }
  | { kind: "error"; message: string };

export function UploadForm() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = (form.elements.namedItem("file") as HTMLInputElement).files?.[0];
    if (!file) {
      setOutcome({ kind: "error", message: "Bir PDF dosyası seçin." });
      return;
    }
    setPending(true);
    setOutcome(null);
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await fetch("/api/documents", { method: "POST", body });
      const data = (await response.json()) as
        | { ok: true; created: boolean; document: { id: number; original_filename: string } }
        | { ok: false; message: string };
      if (data.ok) {
        setOutcome({ kind: "done", created: data.created, id: data.document.id, filename: data.document.original_filename });
        form.reset();
        router.refresh();
      } else {
        setOutcome({ kind: "error", message: data.message });
      }
    } catch {
      setOutcome({ kind: "error", message: "Yükleme isteği gönderilemedi." });
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-2">
      <form onSubmit={onSubmit} className="flex flex-wrap items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 py-2">
        <label className="text-sm font-medium" htmlFor="upload-file">
          PDF yükle
        </label>
        <input
          id="upload-file"
          name="file"
          type="file"
          accept="application/pdf,.pdf"
          className="text-sm file:mr-2 file:rounded-md file:border-0 file:bg-zinc-100 file:px-2 file:py-1 file:text-sm"
        />
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-zinc-900 px-3 py-1 text-sm font-medium text-white hover:bg-zinc-700 disabled:opacity-50"
        >
          {pending ? "Yükleniyor…" : "Yükle"}
        </button>
      </form>
      {outcome?.kind === "done" && (
        <p role="status" className="text-sm text-emerald-800">
          {outcome.created ? "Yeni doküman" : "Bu PDF zaten yüklü"}:{" "}
          <Link href={`/documents/${outcome.id}`} className="font-medium underline">
            #{outcome.id} {outcome.filename}
          </Link>
        </p>
      )}
      {outcome?.kind === "error" && (
        <p role="alert" className="max-w-md text-sm text-red-700">
          {outcome.message}
        </p>
      )}
    </div>
  );
}
