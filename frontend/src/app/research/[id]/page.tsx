// A research started from the screen (#89): its progress while it runs, each fund's outcome after.
import Link from "next/link";

import { ResearchLive } from "@/components/research/ResearchLive";
import { DataError, Notice } from "@/components/Notice";
import { getResearch } from "@/lib/data";

export default async function ResearchPage({ params }: PageProps<"/research/[id]">) {
  const id = Number((await params).id);
  const back = (
    <p className="text-xs text-zinc-500">
      <Link href="/funds" className="hover:underline">
        Fon maruziyeti
      </Link>{" "}
      / araştırma {Number.isInteger(id) ? id : ""}
    </p>
  );
  if (!Number.isInteger(id) || id < 1) {
    return (
      <div className="space-y-4">
        {back}
        <Notice tone="warning" title="Geçersiz araştırma numarası" />
      </div>
    );
  }
  const result = await getResearch(id);
  if (!result.ok) {
    return (
      <div className="space-y-4">
        {back}
        {result.reason === "not_found" ? (
          <Notice tone="warning" title="Araştırma bulunamadı" />
        ) : (
          <DataError what="Araştırma" message={result.message} />
        )}
      </div>
    );
  }
  const job = result.data;
  return (
    <div className="space-y-4">
      <div>
        {back}
        <h1 className="text-xl font-semibold">
          <span className="font-mono">{job.fund_code}</span> araştırması
          {job.as_of && <span className="ml-2 text-sm font-normal text-zinc-500">({job.as_of} tarihine en yakın rapor)</span>}
        </h1>
      </div>
      <ResearchLive initial={job} />
    </div>
  );
}
