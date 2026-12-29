"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { SetupPicker } from "@/components/onboarding/SetupPicker";
import { SetupProgress } from "@/components/onboarding/SetupProgress";
import type { OnboardingResult } from "@/types";

/** A running setup is remembered so a reload, or a look at another page, comes back
 *  to its progress instead of an empty form. Cleared once the backfill ends. */
const STORAGE_KEY = "murmur.onboarding";

function readStored(): OnboardingResult | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function store(result: OnboardingResult | null) {
  try {
    if (result) localStorage.setItem(STORAGE_KEY, JSON.stringify(result));
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* Storage can be unavailable (private mode); only resuming is lost. */
  }
}

const forget = () => store(null);

export default function OnboardingPage() {
  const [result, setResult] = useState<OnboardingResult | null>(null);
  // Storage is client-only, so wait for it rather than flash the form first.
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setResult(readStored());
    setReady(true);
  }, []);

  function handleStarted(next: OnboardingResult) {
    if (next.backfill.status === "running") store(next);
    setResult(next);
    window.scrollTo({ top: 0 });
  }

  function handleReset() {
    forget();
    setResult(null);
  }

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-[18px] font-semibold leading-tight">Quick setup</h1>
        <p className="mt-1 text-[13px] text-muted-foreground">
          Pick what you follow. Murmur fills your watchlist, subscribes you to matching shows and
          pulls in recent filings and episodes.
        </p>
      </div>

      {!ready ? (
        <div className="flex h-32 items-center justify-center">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : result ? (
        <SetupProgress result={result} onEnded={forget} onReset={handleReset} />
      ) : (
        <SetupPicker onStarted={handleStarted} />
      )}
    </div>
  );
}
