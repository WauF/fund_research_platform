"use client";

// Which of the fund's reports the exposure screen opens on (#92). The choice is in the URL as
// as_of, so a link to a result keeps its date; "latest" asks for the newest report even when
// DEFAULT_AS_OF pins another one.
import { useRouter } from "next/navigation";

import { formatDate } from "@/lib/format";
import { LATEST_AS_OF, query } from "@/lib/url";

type Props = {
  code: string;
  /** Period ends the fund can be opened on, newest first (GET /funds/{code}/periods). */
  periods: string[];
  /** The as_of in use: a date, or null for the newest report. */
  selected: string | null;
  compare: string;
  /** Keep the "not reviewed yet" view (decision 0017) when the date changes. */
  unreviewed?: boolean;
};

export function PeriodSelect({ code, periods, selected, compare, unreviewed = false }: Props) {
  const router = useRouter();
  // A pinned date that is not a period end itself (as_of=2026-10-02) still shows as chosen.
  const options = selected && !periods.includes(selected) ? [selected, ...periods] : periods;

  function onChange(value: string) {
    router.push(`/funds/${code}${query({ as_of: value, compare, unreviewed: unreviewed ? "1" : undefined })}`);
  }

  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-zinc-600">Dönem</span>
      <select
        value={selected ?? LATEST_AS_OF}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm"
      >
        <option value={LATEST_AS_OF}>En yeni rapor</option>
        {options.map((period) => (
          <option key={period} value={period}>
            {formatDate(period)}
          </option>
        ))}
      </select>
    </label>
  );
}
