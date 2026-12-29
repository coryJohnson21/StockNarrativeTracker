"use client";

import { useId, useState } from "react";
import { Check } from "lucide-react";
import { requestEarlyAccess } from "@/lib/api";

export function EarlyAccessForm() {
  const id = useId();
  const [email, setEmail] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (state === "sending") return;
    setState("sending");
    try {
      await requestEarlyAccess(email);
      setState("done");
    } catch {
      setState("error");
    }
  }

  if (state === "done") {
    return (
      <p role="status" className="flex min-h-[44px] items-center gap-2 text-[14px] text-foreground">
        <Check className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
        You&apos;re on the list. We&apos;ll email you when there&apos;s a spot.
      </p>
    );
  }

  return (
    <form onSubmit={submit} className="w-full max-w-[440px]">
      <div className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor={id} className="sr-only">Email address</label>
        <input
          id={id}
          type="email"
          required
          maxLength={254}
          autoComplete="email"
          placeholder="you@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="h-11 min-w-0 rounded-sm border border-[#2a2a2f] bg-card px-3 text-[16px] text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:flex-1 sm:text-[14px]"
        />
        <button
          type="submit"
          disabled={state === "sending"}
          className="h-11 shrink-0 rounded-sm bg-[#e8e6e3] px-4 text-[14px] font-medium text-[#0b0b0c] transition-colors hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
        >
          {state === "sending" ? "Sending…" : "Get early access"}
        </button>
      </div>
      {state === "error" && (
        <p role="alert" className="mt-2 text-[13px] text-down">
          That didn&apos;t go through. Check the address and try again.
        </p>
      )}
    </form>
  );
}
