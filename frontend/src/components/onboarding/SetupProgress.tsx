"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertCircle, Check, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { getOnboardingBackfill } from "@/lib/api";
import type { OnboardingBackfill, OnboardingResult } from "@/types";

const POLL_MS = 2000;

/** One "what happened" line: a label, a count, and the names behind it. */
function ResultRow({ label, items, mono }: { label: string; items: string[]; mono?: boolean }) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-col gap-0.5 border-t border-border py-2 sm:flex-row sm:gap-4">
      <dt className="shrink-0 text-[12px] text-muted-foreground sm:w-48">
        {label} <span className="font-mono">{items.length}</span>
      </dt>
      <dd className={`min-w-0 text-[12px] ${mono ? "font-mono" : ""}`}>{items.join(mono ? " " : ", ")}</dd>
    </div>
  );
}

export function SetupProgress({
  result,
  onEnded,
  onReset,
}: {
  result: OnboardingResult;
  /** The backfill finished or can no longer be followed. */
  onEnded: () => void;
  onReset: () => void;
}) {
  const [job, setJob] = useState<OnboardingBackfill>(result.backfill);
  const [lost, setLost] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const jobId = result.backfill.job_id;

  useEffect(() => {
    if (!jobId || result.backfill.status !== "running") return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;

    async function poll(id: string) {
      try {
        const next = await getOnboardingBackfill(id);
        if (!alive) return;
        setRetrying(false);
        setJob(next);
        if (next.status !== "running") {
          onEnded();
          return;
        }
      } catch (e) {
        if (!alive) return;
        // The API forgets jobs when it restarts, and the restart kills the backfill
        // too. Any other failure may be a blip, so keep asking.
        if (e instanceof Error && e.message === "Backfill not found") {
          setLost(true);
          onEnded();
          return;
        }
        setRetrying(true);
      }
      timer = setTimeout(() => poll(id), POLL_MS);
    }

    poll(jobId);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [jobId, result.backfill.status, onEnded]);

  const running = job.status === "running" && !lost;
  const pct = job.steps_total > 0 ? Math.round((job.steps_done / job.steps_total) * 100) : 0;

  return (
    <div className="space-y-5">
      <section className="rounded-lg border border-border bg-card p-4">
        {lost ? (
          <div role="alert" className="flex items-start gap-2 text-[13px]">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-down" />
            <p>
              The server restarted, which stopped the backfill. Your watchlist and subscriptions are
              saved. Use Refresh all on the Subscriptions page to pull in recent episodes.
            </p>
          </div>
        ) : job.status === "skipped" ? (
          <div className="flex items-start gap-2 text-[13px]">
            <Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <p>Setup saved. No backfill was started{job.detail ? `: ${job.detail}.` : "."}</p>
          </div>
        ) : (
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-4 text-[13px]">
              <p role="status" className="flex min-w-0 items-center gap-2 font-medium">
                {running ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" />
                ) : (
                  <Check className="h-4 w-4 shrink-0 text-primary" />
                )}
                <span className="truncate">
                  {running ? job.current_step ?? "Starting" : "Backfill finished"}
                </span>
              </p>
              <p className="shrink-0 font-mono text-[12px] text-muted-foreground">
                {job.steps_done}/{job.steps_total}
              </p>
            </div>
            <Progress value={pct} aria-label="Backfill progress" className="h-1.5" />
            <p className="text-[12px] text-muted-foreground">
              <span className="font-mono">{job.sources_created}</span>{" "}
              {job.sources_created === 1 ? "source" : "sources"} added
              {running && ". You can leave this page; setup keeps running."}
            </p>
            {running && retrying && (
              <p className="text-[12px] text-down">Can&apos;t reach the server. Trying again.</p>
            )}
            {job.failed_steps.length > 0 && (
              <p className="text-[12px] text-down">Failed: {job.failed_steps.join(", ")}</p>
            )}
          </div>
        )}
      </section>

      <dl className="border-b border-border">
        <ResultRow label="Added to watchlist" items={result.tickers_added} mono />
        <ResultRow label="Already on watchlist" items={result.tickers_existing} mono />
        <ResultRow label="Not recognised by Yahoo" items={result.tickers_unresolved} mono />
        <ResultRow label="Subscribed" items={result.feeds_added} />
        <ResultRow label="Already subscribed" items={result.feeds_existing} />
      </dl>

      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/dashboard">Open dashboard</Link>
        </Button>
        <Button asChild size="sm" variant="outline">
          <Link href="/watchlist">Watchlist</Link>
        </Button>
        <Button asChild size="sm" variant="outline">
          <Link href="/subscriptions">Subscriptions</Link>
        </Button>
        {!running && (
          <Button size="sm" variant="ghost" onClick={onReset}>
            Add more
          </Button>
        )}
      </div>
    </div>
  );
}
