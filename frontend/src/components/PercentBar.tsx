// A weight as a percent with a horizontal bar (CSS only, SPEC-0004 REQ-31, REQ-32).
import { formatPercent } from "@/lib/format";

export function PercentBar({ value, max = 1, tone = "bg-sky-500" }: { value: number; max?: number; tone?: string }) {
  const width = Math.max(0, Math.min(100, (Math.abs(value) / (max || 1)) * 100));
  return (
    <div className="h-2 w-full min-w-16 overflow-hidden rounded-full bg-zinc-100" aria-hidden>
      <div className={`h-full rounded-full ${tone}`} style={{ width: `${width}%` }} />
    </div>
  );
}

export function PercentText({ value }: { value: number | string }) {
  return <span className="tabular-nums">{formatPercent(value)}</span>;
}
