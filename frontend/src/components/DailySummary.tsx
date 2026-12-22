"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getDailySummary } from "@/lib/api";
import { directionClass, formatDay, signedPct } from "@/lib/stories";
import { cn } from "@/lib/utils";
import type { DailySummary as Summary, SummaryEvent } from "@/types";

function Column({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <h3 className="mb-3 text-[13px] font-medium text-muted-foreground">{title}</h3>
      {children}
    </div>
  );
}

function Markets({ summary }: { summary: Summary }) {
  if (summary.indicators.length === 0) {
    return <p className="text-sm text-muted-foreground">Market prices couldn&apos;t be loaded.</p>;
  }
  return (
    <dl className="space-y-2">
      {summary.indicators.map((i) => (
        <div key={i.label} className="flex items-baseline justify-between gap-3 text-sm">
          <dt className="min-w-0 truncate text-foreground/80">{i.label}</dt>
          <dd className="shrink-0 tabular-nums">
            {i.value}
            <span
              className={cn(
                "ml-2 inline-block w-14 text-right text-[13px]",
                i.directional ? directionClass(i.direction) : "text-muted-foreground"
              )}
            >
              {i.change}
            </span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function BigStories({ summary }: { summary: Summary }) {
  if (summary.stories.length === 0) {
    return <p className="text-sm text-muted-foreground">No major stories in the last few days.</p>;
  }
  return (
    <ul className="space-y-3">
      {summary.stories.map((s) => (
        <li key={s.ticker} className="text-sm leading-snug">
          <Link href={`/stocks/${s.ticker}`} className="hover:text-primary">
            {s.headline}
          </Link>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {s.ticker}
            {s.excess_pct != null && (
              <>
                {" · "}
                <span className={cn("tabular-nums", directionClass(s.excess_pct))}>{signedPct(s.excess_pct)}</span> vs SPY
              </>
            )}
            {s.channel_count > 1 && ` · ${s.channel_count} outlets`}
          </p>
        </li>
      ))}
    </ul>
  );
}

function eventTime(e: SummaryEvent): string | null {
  return e.at ? new Date(e.at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : null;
}

function Upcoming({ summary }: { summary: Summary }) {
  return (
    <>
      <ul className="space-y-2.5">
        {summary.events.map((e) => (
          <li key={`${e.date}-${e.title}`} className="flex gap-3 text-sm leading-snug">
            <time dateTime={e.at ?? e.date} className="w-20 shrink-0 text-muted-foreground">
              {formatDay(e.date, { weekday: "short", month: "short", day: "numeric" })}
            </time>
            <div className="min-w-0">
              {e.ticker ? (
                <Link href={`/stocks/${e.ticker}`} className="hover:text-primary">{e.title}</Link>
              ) : (
                <span className={cn(e.major && "font-medium")}>{e.title}</span>
              )}
              {(e.at || e.detail) && (
                <p className="mt-0.5 text-xs text-muted-foreground">{[eventTime(e), e.detail].filter(Boolean).join(" · ")}</p>
              )}
            </div>
          </li>
        ))}
      </ul>
      {!summary.calendar_available ? (
        <p className={cn("text-xs text-muted-foreground", summary.events.length > 0 && "mt-3")}>
          The economic calendar couldn&apos;t be checked, so releases may be missing.
        </p>
      ) : (
        summary.events.length === 0 && (
          <p className="text-sm text-muted-foreground">Nothing major scheduled for the rest of the week.</p>
        )
      )}
    </>
  );
}

function Skeleton() {
  return (
    <div className="animate-pulse space-y-3" role="status" aria-label="Preparing today's summary">
      <div className="h-4 w-11/12 rounded bg-muted" />
      <div className="h-4 w-4/5 rounded bg-muted" />
      <div className="h-32 rounded bg-muted/50" />
    </div>
  );
}

/** The state of the market in one panel: what it did, what mattered, what's next. */
export function DailySummary() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let alive = true;
    getDailySummary()
      .then((s) => alive && setSummary(s))
      .catch(() => alive && setError(true));
    return () => {
      alive = false;
    };
  }, []);

  return (
    <section className="rounded-xl border border-border/60 bg-card p-5 sm:p-6" aria-labelledby="daily-summary">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="daily-summary" className="text-lg font-medium tracking-tight">Daily summary</h2>
        {summary && (
          <p className="text-[13px] text-muted-foreground">
            {formatDay(summary.date, { weekday: "long", month: "long", day: "numeric" })}
          </p>
        )}
      </div>

      {error ? (
        <p className="text-sm text-muted-foreground">Today&apos;s summary couldn&apos;t be loaded. Refresh to try again.</p>
      ) : !summary ? (
        <Skeleton />
      ) : (
        <>
          {summary.overview && <p className="max-w-[80ch] text-[15px] leading-relaxed">{summary.overview}</p>}
          {summary.macro && (
            <p className="mt-2 max-w-[80ch] text-sm leading-relaxed text-foreground/70">{summary.macro}</p>
          )}
          <div className="mt-5 grid grid-cols-1 gap-x-10 gap-y-6 border-t border-border/60 pt-5 md:grid-cols-2 xl:grid-cols-3">
            <Column title={summary.markets_as_of ? `Markets, ${formatDay(summary.markets_as_of)}` : "Markets"}>
              <Markets summary={summary} />
            </Column>
            <Column title="Biggest stories">
              <BigStories summary={summary} />
            </Column>
            <Column title="Coming up">
              <Upcoming summary={summary} />
            </Column>
          </div>
        </>
      )}
    </section>
  );
}
