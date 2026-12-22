"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";
import { getStoryFeed } from "@/lib/api";
import { cn } from "@/lib/utils";
import { FeedStoryCard } from "./FeedStoryCard";
import type { FeedStory } from "@/types";

const WINDOWS = [
  { days: 1, label: "24h" },
  { days: 3, label: "3d" },
  { days: 7, label: "7d" },
];
const INITIAL = 6; // fills whole rows at two and three columns

/** What matters across every stock right now, most important first. */
export function StoryFeed() {
  const [days, setDays] = useState(3);
  const [stories, setStories] = useState<FeedStory[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // Ignore a slow response for a window the reader has already left.
    let alive = true;
    setStories(null);
    setError(null);
    setShowAll(false);
    getStoryFeed(days)
      .then((r) => alive && setStories(r.stories))
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [days, attempt]);

  const visible = showAll ? stories : stories?.slice(0, INITIAL);

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 pb-4">
        <div className="space-y-0.5">
          <h2 className="text-lg font-medium tracking-tight">Top stories</h2>
          <p className="text-[13px] text-muted-foreground">Ranked by reach, speed, price move and novelty</p>
        </div>
        <div className="flex items-center gap-0.5 rounded-lg bg-muted/60 p-1" role="group" aria-label="Time window">
          {WINDOWS.map((w) => (
            <button
              key={w.days}
              type="button"
              onClick={() => setDays(w.days)}
              aria-pressed={days === w.days}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs transition-colors",
                days === w.days ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground"
              )}
            >
              {w.label}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div className="flex flex-wrap items-center gap-2 py-6 text-sm text-down">
          <AlertCircle className="h-4 w-4 shrink-0" />
          Couldn&apos;t load stories: {error}
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="text-muted-foreground underline underline-offset-2 hover:text-foreground"
          >
            Try again
          </button>
        </div>
      ) : !stories || !visible ? (
        <div className="flex h-40 items-center justify-center" role="status" aria-label="Loading stories">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : stories.length === 0 ? (
        <p className="py-16 text-center text-sm text-muted-foreground">
          No stories in the last {days === 1 ? "24 hours" : `${days} days`}.{" "}
          {days < 7 ? (
            "Try a longer window."
          ) : (
            <Link href="/ingest" className="text-foreground underline-offset-2 hover:underline">
              Add content to get started.
            </Link>
          )}
        </p>
      ) : (
        <>
          <ul className="grid grid-cols-1 gap-4 lg:grid-cols-2 2xl:grid-cols-3">
            {visible.map((s) => (
              <li key={s.id} className="min-w-0">
                <FeedStoryCard story={s} />
              </li>
            ))}
          </ul>
          {stories.length > INITIAL && (
            <button
              type="button"
              onClick={() => setShowAll((v) => !v)}
              className="mx-auto mt-5 block rounded-lg px-4 py-2 text-[13px] text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground"
            >
              {showAll ? "Show fewer" : `Show all ${stories.length} stories`}
            </button>
          )}
        </>
      )}
    </section>
  );
}
