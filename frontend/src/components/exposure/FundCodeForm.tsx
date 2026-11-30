"use client";

// One field, the fund code. It opens /funds/<CODE> in upper case (SPEC-0004, REQ-29).
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

export function FundCodeForm() {
  const router = useRouter();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = code.trim().toUpperCase();
    if (!/^[A-Z0-9]{2,6}$/.test(value)) {
      setError("Fon kodu 2–6 harf veya rakam olmalı (örneğin IRF).");
      return;
    }
    setError(null);
    router.push(`/funds/${value}`);
  }

  return (
    <form onSubmit={onSubmit} className="space-y-1">
      <label htmlFor="fund-code" className="text-sm font-medium">
        Fon kodu
      </label>
      <div className="flex gap-2">
        <input
          id="fund-code"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          placeholder="IRF"
          autoComplete="off"
          className="w-40 rounded-md border border-zinc-300 bg-white px-2 py-1.5 font-mono text-sm uppercase"
          aria-invalid={Boolean(error)}
        />
        <button type="submit" className="rounded-md bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700">
          Maruziyeti göster
        </button>
      </div>
      {error && <p className="text-xs text-red-700">{error}</p>}
    </form>
  );
}
