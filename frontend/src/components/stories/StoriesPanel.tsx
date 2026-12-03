"use client";

import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { getStockStories } from "@/lib/api";
import { parseUtc } from "@/lib/stories";
import { cn } from "@/lib/utils";
import { StoryCard } from "./StoryCard";
import type { StockStories } from "@/types";

type Sort = "covered" | "latest";
const INITIAL = 8;

/** The developments being covered about a stock: each story with who broke it,
 *  how it spread and what the stock did after. */
export function StoriesPanel({ ticker }: { ticker: string }) {
  const [data, setData] = useState<StockStories | null>(null);
  const [sort, setSort] = useState<Sort>("covered");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    setData(null);
    getStockStories(ticker).then(setData).catch(() => setData(null));
  }, [ticker]);

  const stories = useMemo(() => {
    if (!data) return [];
    const list = [...data.stories];
    if (sort === "latest") list.sort((a, b) => parseUtc(b.last_seen).getTime() - parseUtc(a.last_seen).getTime());
    return list;
  }, [data, sort]);

  if (!data || data.stories.length === 0) return null;
  const visible = showAll ? stories : stories.slice(0, INITIAL);

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1.5">
            <CardTitle className="text-base">Stories</CardTitle>
            <CardDescription>
              {data.story_count} distinct stor{data.story_count === 1 ? "y" : "ies"} across {data.assigned_count} mention
              {data.assigned_count === 1 ? "" : "s"} in the last {data.window_days} days
              {data.echo_ratio != null && data.echo_ratio > 0 && (
                <>
                  {" "}— <span className="text-foreground">{Math.round(data.echo_ratio * 100)}%</span> of coverage repeats a
                  story already running
                </>
              )}
              {data.novelty_7d != null && (
                <>
                  . This week&apos;s novelty:{" "}
                  <span className={data.novelty_7d >= 0.5 ? "text-violet-400" : "text-foreground"}>
                    {data.novelty_7d.toFixed(2)}
                  </span>
                </>
              )}
              .
            </CardDescription>
          </div>
          <div className="flex items-center gap-0.5 rounded-sm border border-border p-0.5">
            {(
              [
                ["covered", "Most covered"],
                ["latest", "Latest"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSort(key)}
                aria-pressed={sort === key}
                className={cn(
                  "rounded-[2px] px-2 py-1 font-mono text-[11px] transition-colors",
                  sort === key ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </CardHeader>
      <CardContent>
        <ul className="divide-y divide-border">
          {visible.map((s) => (
            <StoryCard key={s.id} story={s} />
          ))}
        </ul>
        {stories.length > INITIAL && (
          <button
            type="button"
            onClick={() => setShowAll((v) => !v)}
            className="mt-3 text-xs text-muted-foreground hover:text-foreground"
          >
            {showAll ? "Show fewer" : `Show all ${stories.length}`}
          </button>
        )}
      </CardContent>
    </Card>
  );
}
