"use client";

// Route error boundary. The header of the root layout stays visible (SPEC-0004, REQ-09).
export default function RouteError({ error, retry }: { error: unknown; retry: () => void }) {
  const message = error instanceof Error ? error.message : String(error);
  const digest = error instanceof Error && "digest" in error ? String(error.digest) : null;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      <p className="font-semibold">Sayfa gösterilemedi</p>
      <p className="mt-1">{message}</p>
      {digest && <p className="mt-1 font-mono text-xs">Hata kimliği: {digest}</p>}
      <button
        type="button"
        onClick={() => retry()}
        className="mt-3 rounded-md border border-red-300 bg-white px-3 py-1 text-xs font-medium hover:bg-red-100"
      >
        Tekrar dene
      </button>
    </div>
  );
}
