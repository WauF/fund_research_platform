"use client";

// The reviewer's name for corrections and resolutions (#33: a decision without a reviewer isn't
// a review). There are no accounts yet, so the name is typed once and kept in this browser.
import { useSyncExternalStore } from "react";

const KEY = "reviewer-name";
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The saved name and a setter that keeps it for the next review, in every form on the page. */
export function useReviewerName(): [string, (name: string) => void] {
  const name = useSyncExternalStore(
    subscribe,
    () => window.localStorage.getItem(KEY) ?? "",
    () => "",
  );
  function setName(next: string) {
    window.localStorage.setItem(KEY, next);
    for (const listener of listeners) listener();
  }
  return [name, setName];
}

export function ReviewerNameField({
  id,
  error,
  className,
  invalidClassName,
  hideLabel = false,
}: {
  id: string;
  error?: string;
  className: string;
  invalidClassName: string;
  /** The placeholder says it: keep the label for screen readers only. */
  hideLabel?: boolean;
}) {
  const [name, setName] = useReviewerName();
  return (
    <div>
      <label className={hideLabel ? "sr-only" : "text-xs text-zinc-600"} htmlFor={id}>
        Adınız
      </label>
      <input
        id={id}
        value={name}
        onChange={(event) => setName(event.target.value)}
        autoComplete="name"
        maxLength={64}
        placeholder="Adınız"
        className={`${className} ${error ? invalidClassName : ""}`}
        aria-invalid={Boolean(error)}
      />
      {error && <p className="mt-1 text-xs text-red-700">{error}</p>}
    </div>
  );
}
