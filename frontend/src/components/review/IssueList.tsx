// Validation issues as a short list: a Turkish title and one line with the numbers. The backend's
// code and sentence stay in the hover title for whoever needs them.
import type { IssueOut } from "@/lib/data/types";
import { describeIssue } from "@/lib/issues";

export function IssueList({ issues }: { issues: IssueOut[] }) {
  return (
    <ul className="space-y-2">
      {issues.map((issue, index) => {
        const { title, detail } = describeIssue(issue);
        return (
          <li key={index} title={`${issue.code}: ${issue.message}`} className="flex gap-2">
            <span aria-hidden className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
            <div className="min-w-0">
              <p className="font-medium">
                {title}
                {issue.after_correction && (
                  <span className="ml-2 rounded border border-amber-300 px-1 text-xs font-normal">düzeltmeden sonra</span>
                )}
              </p>
              {detail && <p className="break-words text-xs text-amber-800/80 tabular-nums">{detail}</p>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
