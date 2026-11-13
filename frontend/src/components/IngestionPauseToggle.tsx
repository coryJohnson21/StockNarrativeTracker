"use client";

import { useState } from "react";
import { Loader2, Pause, Play } from "lucide-react";
import { Button } from "@/components/ui/button";
import { setIngestionPaused, type IngestionPlatform } from "@/lib/api";

/** Pauses or resumes scheduled polling for a whole platform. Subscriptions are
 *  kept, so resuming picks up where it left off. */
export function IngestionPauseToggle({
  platform,
  paused,
  onChange,
}: {
  platform: IngestionPlatform;
  paused: boolean;
  onChange: (paused: boolean) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function toggle() {
    setSaving(true);
    setError(null);
    try {
      const r = await setIngestionPaused(platform, !paused);
      onChange(r.paused);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        type="button"
        variant={paused ? "default" : "outline"}
        size="sm"
        onClick={toggle}
        disabled={saving}
        title={paused ? "Resume scheduled polling" : "Stop scheduled polling without unsubscribing"}
      >
        {saving ? (
          <Loader2 className="h-4 w-4 animate-spin mr-2" />
        ) : paused ? (
          <Play className="h-4 w-4 mr-2" />
        ) : (
          <Pause className="h-4 w-4 mr-2" />
        )}
        {paused ? "Resume ingestion" : "Pause ingestion"}
      </Button>
      {error && <p className="text-xs text-red-400">{error}</p>}
    </div>
  );
}

export function IngestionPausedBanner() {
  return (
    <div className="flex items-center gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-500">
      <Pause className="h-4 w-4 shrink-0" />
      Ingestion is paused. Scheduled polls are skipped, so no new posts are fetched or sent for extraction.
      Your feeds stay subscribed. &ldquo;Poll now&rdquo; on a single feed still works.
    </div>
  );
}
