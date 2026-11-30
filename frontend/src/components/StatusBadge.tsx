// Status badges with the same colors on all screens (SPEC-0004, REQ-20).
const COLORS: Record<string, string> = {
  ok: "bg-emerald-100 text-emerald-800 ring-emerald-600/20",
  ready: "bg-emerald-100 text-emerald-800 ring-emerald-600/20",
  needs_review: "bg-amber-100 text-amber-800 ring-amber-600/30",
  not_ready: "bg-amber-100 text-amber-800 ring-amber-600/30",
  unresolved: "bg-orange-100 text-orange-800 ring-orange-600/30",
  cut_off: "bg-zinc-100 text-zinc-600 ring-zinc-500/30",
  corrected: "bg-sky-100 text-sky-800 ring-sky-600/30",
};

const NEUTRAL = "bg-zinc-50 text-zinc-700 ring-zinc-500/20";

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-md px-1.5 py-0.5 font-mono text-xs font-medium ring-1 ring-inset ${COLORS[status] ?? NEUTRAL}`}
    >
      {label ?? status}
    </span>
  );
}
