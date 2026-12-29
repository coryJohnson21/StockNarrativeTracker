"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getDailySummary } from "@/lib/api";
import { directionClass, formatDay, parseUtc, signedPct } from "@/lib/stories";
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

const SPARK_W = 100;
const SPARK_H = 26;

/** About a month of closes. Drawn in a neutral colour because the change beside it
 *  already says up or down, for one day rather than the month. */
function Trend({ closes }: { closes: number[] }) {
  if (closes.length < 2) return null;
  const min = Math.min(...closes);
  const span = Math.max(...closes) - min || 1;
  const points = closes.map(
    (c, i) => `${((i / (closes.length - 1)) * SPARK_W).toFixed(1)},${(SPARK_H - 2 - ((c - min) / span) * (SPARK_H - 4)).toFixed(1)}`
  );
  return (
    <svg
      viewBox={`0 0 ${SPARK_W} ${SPARK_H}`}
      preserveAspectRatio="none"
      className="mt-3 h-[26px] w-full text-muted-foreground/70"
      aria-hidden="true"
    >
      <polyline
        points={points.join(" ")}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

function monthRange(closes: number[]): string | undefined {
  if (closes.length < 2) return undefined;
  const f = (n: number) => n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return `Past month: low ${f(Math.min(...closes))}, high ${f(Math.max(...closes))}`;
}

function Markets({ summary }: { summary: Summary }) {
  if (summary.indicators.length === 0) {
    return <p className="mt-5 text-sm text-muted-foreground">Market prices couldn&apos;t be loaded.</p>;
  }
  return (
    <div className="mt-5">
      {/* The 1px gaps show the border colour through, so dividers follow any wrap. */}
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-border/60 bg-border/60 sm:grid-cols-3 xl:grid-cols-6">
        {summary.indicators.map((i) => (
          <div key={i.label} className="bg-card px-4 py-3" title={monthRange(i.trend)}>
            <dt className="truncate text-xs text-muted-foreground">{i.label}</dt>
            <dd className="mt-1">
              <span className="flex flex-wrap items-baseline justify-between gap-x-2 tabular-nums">
                <span className="text-lg font-medium tracking-tight">{i.value}</span>
                <span className={cn("text-[13px]", i.directional ? directionClass(i.direction) : "text-muted-foreground")}>
                  {i.change}
                </span>
              </span>
              <Trend closes={i.trend} />
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-muted-foreground">
        {summary.markets_as_of && `Close on ${formatDay(summary.markets_as_of)}, with the change on the day. `}
        Lines show the past month.
      </p>
    </div>
  );
}

function WorldEvents({ summary }: { summary: Summary }) {
  return (
    <ul className="divide-y divide-border/60">
      {summary.world_events.map((e) => (
        <li key={e.name} className="py-3.5 first:pt-0 last:pb-0">
          <p className="text-xs text-muted-foreground">
            {e.outlets.length > 1 ? `${e.outlets.length} outlets` : `Reported by ${e.outlets[0]}`}
            {e.sectors.length > 0 && ` · Affects ${e.sectors.join(", ")}`}
          </p>
          <p className="mt-1 text-[15px] font-medium leading-snug">{e.name}</p>
          <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-foreground/70">{e.summary}</p>
        </li>
      ))}
    </ul>
  );
}

function BigStories({ summary }: { summary: Summary }) {
  if (summary.stories.length === 0) {
    return <p className="text-sm text-muted-foreground">No major company news in the last three days.</p>;
  }
  return (
    <ul className="divide-y divide-border/60">
      {summary.stories.map((s) => (
        <li key={s.ticker} className="flex items-start justify-between gap-6 py-3.5 first:pt-0 last:pb-0">
          <div className="min-w-0">
            <p className="text-xs text-muted-foreground">
              {s.company_name && s.company_name !== s.ticker ? `${s.company_name} · ${s.ticker}` : s.ticker}
              {s.channel_count > 1 && ` · ${s.channel_count} outlets`}
            </p>
            <Link href={`/stocks/${s.ticker}`} className="mt-1 block text-[15px] font-medium leading-snug hover:text-primary">
              {s.headline}
            </Link>
            {s.takeaway && <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-foreground/70">{s.takeaway}</p>}
          </div>
          {s.excess_pct != null && (
            <p className="shrink-0 text-right" title="Return since the story broke, minus the S&P 500's">
              <span className={cn("block text-[15px] font-medium tabular-nums", directionClass(s.excess_pct))}>
                {signedPct(s.excess_pct)}
              </span>
              <span className="text-xs text-muted-foreground">vs SPY</span>
            </p>
          )}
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
    <div className="mt-5 animate-pulse space-y-3" role="status" aria-label="Preparing today's summary">
      <div className="h-24 rounded-lg bg-muted/50" />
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

  const updated =
    summary && parseUtc(summary.generated_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  return (
    <section className="rounded-xl border border-border/60 bg-card p-5 sm:p-7" aria-labelledby="daily-summary">
      {summary && (
        <p className="mb-1.5 text-[13px] text-muted-foreground">
          {formatDay(summary.date, { weekday: "long", month: "long", day: "numeric" })} · Updated {updated}
        </p>
      )}
      <h2 id="daily-summary" className="max-w-[40ch] text-balance text-2xl font-medium leading-tight tracking-tight">
        {summary?.headline ?? "Daily summary"}
      </h2>

      {error ? (
        <p className="mt-3 text-sm text-muted-foreground">Today&apos;s summary couldn&apos;t be loaded. Refresh to try again.</p>
      ) : !summary ? (
        <Skeleton />
      ) : (
        <>
          <Markets summary={summary} />
          {summary.overview && <p className="mt-5 max-w-[80ch] text-[15px] leading-relaxed">{summary.overview}</p>}
          {summary.macro && (
            <p className="mt-2 max-w-[80ch] text-sm leading-relaxed text-foreground/70">{summary.macro}</p>
          )}
          <div className="mt-6 grid grid-cols-1 gap-x-12 gap-y-8 border-t border-border/60 pt-6 lg:grid-cols-[3fr_2fr]">
            <div className="space-y-8">
              {summary.world_events.length > 0 && (
                <Column title="World events">
                  <WorldEvents summary={summary} />
                </Column>
              )}
              <Column title="Biggest stories">
                <BigStories summary={summary} />
              </Column>
            </div>
            <Column title="Coming up">
              <Upcoming summary={summary} />
            </Column>
          </div>
        </>
      )}
    </section>
  );
}
