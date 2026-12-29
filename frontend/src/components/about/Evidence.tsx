"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Loader2 } from "lucide-react";
import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, XAxis, YAxis } from "recharts";
import { Card, CardContent } from "@/components/ui/card";
import { StoryPrice } from "@/components/stories/StoryCard";
import { getAlerts, getBacktest, getPodcastFeeds, getSourceReliability } from "@/lib/api";
import { evidenceLevel, isExcludedSourceType } from "@/lib/research";
import { directionClass, signedPct } from "@/lib/stories";
import type { BacktestResult, SourceReliability, Story } from "@/types";

const HORIZON = 20;
const MAX_CHANNELS = 8;
const MAX_STORIES = 6;

/** Each section loads on its own, so a slow backtest or one failed endpoint
 *  doesn't blank the rest of the page. `load` must be a stable reference. */
function useEvidence<T>(load: () => Promise<T>): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    load()
      .then((d) => !cancelled && setData(d))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "request failed"));
    return () => { cancelled = true; };
  }, [load]);
  return { data, error };
}

function Section({ title, intro, error, loading, children }: {
  title: string;
  intro: string;
  error: string | null;
  loading: boolean;
  children: React.ReactNode;
}) {
  return (
    <section>
      <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
      <p className="mt-1.5 max-w-[68ch] text-sm leading-relaxed text-muted-foreground">{intro}</p>
      <Card className="mt-4">
        <CardContent className="p-4 sm:p-6">
          {error ? (
            <p className="text-sm text-muted-foreground">Couldn&apos;t load these results: {error}</p>
          ) : loading ? (
            <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading results…
            </div>
          ) : (
            children
          )}
        </CardContent>
      </Card>
    </section>
  );
}

/** The answer in words, derived from the score's t-stat so the copy can't claim
 *  more than the data does -- including when the result is null or inverted. */
function scoreVerdict(t: number | null): string {
  const level = evidenceLevel(t);
  if (t === null || level === "none") return "Too early to say: there aren't enough days to test yet.";
  if (level === "noise") return "Not shown so far: the score's ranking of returns is indistinguishable from noise.";
  if (level === "suggestive") {
    return t > 0
      ? "Suggestive, not proven: higher scores have tended to be followed by better returns."
      : "Suggestive, and inverted: higher scores have tended to be followed by worse returns.";
  }
  return t > 0
    ? "Yes, in this sample: higher scores were followed by better returns."
    : "Yes, but inverted: in this sample higher scores were followed by worse returns.";
}

const loadBacktest = () => getBacktest({ horizon: HORIZON, min_mentions_7d: 1 });

function BacktestBody({ result }: { result: BacktestResult }) {
  if (result.n_observations === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No stock-day has a realized {HORIZON}-day return yet. Results appear here once prices catch up.
      </p>
    );
  }
  const score = result.factor_ic.find((f) => f.factor === "score");
  const versus = result.benchmark_available ? `vs ${result.benchmark}` : "raw, no benchmark loaded";
  const bars = result.buckets.map((b) => ({
    name: `Q${b.bucket}`,
    value: b.mean_excess_pct ?? b.mean_return_pct,
    range: `${b.score_min}–${b.score_max}`,
    hitRate: b.hit_rate,
  }));

  return (
    <>
      <p className="text-base font-medium leading-snug">{scoreVerdict(score?.t_stat ?? null)}</p>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {[
          { k: "Top minus bottom fifth", v: signedPct(result.spread_excess_pct, 2), c: directionClass(result.spread_excess_pct) },
          { k: "Rank correlation (IC)", v: score?.ic?.toFixed(3) ?? "—" },
          { k: "t-stat, daily ICs", v: score?.t_stat?.toFixed(2) ?? "—" },
          { k: "Stock-days tested", v: result.n_observations.toLocaleString() },
        ].map(({ k, v, c }) => (
          <div key={k} className="flex flex-col-reverse justify-end">
            <dt className="mt-0.5 text-xs text-muted-foreground">{k}</dt>
            <dd className={`font-mono text-xl tabular-nums ${c ?? ""}`}>{v}</dd>
          </div>
        ))}
      </dl>

      <h3 className="mt-6 text-sm font-medium">
        Mean {HORIZON}-day return by score, lowest fifth to highest ({versus})
      </h3>
      <div className="mt-2 h-44" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={bars} margin={{ top: 8, right: 0, bottom: 0, left: -12 }}>
            <XAxis dataKey="name" tick={{ fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis tick={{ fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v: number) => `${v}%`} />
            <ReferenceLine y={0} stroke="currentColor" strokeOpacity={0.25} />
            <Bar dataKey="value" radius={2} isAnimationActive={false}>
              {bars.map((b) => (
                <Cell key={b.name} fill={b.value >= 0 ? "hsl(var(--up))" : "hsl(var(--down))"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="mt-3 w-full text-xs">
        <thead className="text-muted-foreground">
          <tr className="border-b border-border">
            <th className="py-1.5 text-left font-medium">Fifth</th>
            <th className="py-1.5 text-right font-medium">Score</th>
            <th className="py-1.5 text-right font-medium">Mean return</th>
            <th className="py-1.5 text-right font-medium">Beat {result.benchmark}</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {bars.map((b) => (
            <tr key={b.name} className="border-b border-border/50 last:border-b-0">
              <td className="py-1.5">{b.name}</td>
              <td className="py-1.5 text-right text-muted-foreground">{b.range}</td>
              <td className={`py-1.5 text-right ${directionClass(b.value)}`}>{signedPct(b.value, 2)}</td>
              <td className="py-1.5 text-right">{b.hitRate === null ? "—" : `${(b.hitRate * 100).toFixed(0)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        {result.n_dates} days of scores, {result.date_from} to {result.date_to}. Neighbouring days share most of their
        {" "}{HORIZON}-day window, so the real sample is smaller than the count suggests and the t-stat runs generous.
      </p>
    </>
  );
}

export function BacktestEvidence() {
  const { data, error } = useEvidence(loadBacktest);
  return (
    <Section
      title="Does narrative momentum rank future returns?"
      intro={`Each stock is scored using only what had been published by that day, then compared with its return over the next ${HORIZON} trading days.`}
      error={error}
      loading={!data}
    >
      {data && <BacktestBody result={data} />}
    </Section>
  );
}

interface SourceData {
  channels: SourceReliability[];
  feedIds: Record<string, string>;
}

async function loadSources(): Promise<SourceData> {
  const [rel, feeds] = await Promise.all([
    getSourceReliability(),
    // Only used to link a channel to its per-call record, so losing it is fine.
    getPodcastFeeds().catch(() => ({ feeds: [] })),
  ]);
  return {
    // Most-judged first, not best first: ranking by hit rate would put lucky
    // three-call channels on top and hide the ones that are usually wrong.
    channels: rel.channels
      .filter((c) => c.n_scored > 0 && !isExcludedSourceType(c.source_type))
      .sort((a, b) => b.n_scored - a.n_scored),
    feedIds: Object.fromEntries(feeds.feeds.map((f) => [f.label, f.id])),
  };
}

export function SourceEvidence() {
  const { data, error } = useEvidence(loadSources);
  const horizon = data?.channels[0]?.horizon ?? HORIZON;
  return (
    <Section
      title="Which sources are actually right?"
      intro={`Every explicit buy, sell or avoid call is judged against the stock's return relative to SPY over the next ${horizon} trading days. Sources with a good record count for more in the live score; sources that are usually wrong count for less.`}
      error={error}
      loading={!data}
    >
      {data && (data.channels.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No calls have been judged yet. Each one needs {horizon} trading days of prices after it.
        </p>
      ) : (
        <>
          <table className="w-full text-xs sm:text-sm">
            <thead className="text-xs text-muted-foreground">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-2 text-left font-medium">Source</th>
                <th className="py-1.5 pl-2 text-right font-medium">Judged</th>
                <th className="py-1.5 pl-2 text-right font-medium">Right</th>
                <th className="hidden py-1.5 pl-2 text-right font-medium sm:table-cell">Mean alpha</th>
                <th className="py-1.5 pl-2 text-right font-medium">Weight</th>
              </tr>
            </thead>
            <tbody>
              {data.channels.slice(0, MAX_CHANNELS).map((c) => {
                const feedId = data.feedIds[c.channel_key];
                return (
                  <tr key={c.channel_key} className="border-b border-border/50 last:border-b-0">
                    <td className="break-words py-2 pr-2">
                      {feedId ? (
                        <Link href={`/subscriptions/${feedId}`} className="hover:text-primary">{c.channel_key}</Link>
                      ) : (
                        c.channel_key
                      )}
                    </td>
                    <td className="py-2 pl-2 text-right font-mono text-muted-foreground">{c.n_scored}</td>
                    <td className="py-2 pl-2 text-right font-mono">
                      {c.hit_rate === null ? "—" : `${(c.hit_rate * 100).toFixed(0)}%`}
                    </td>
                    <td className={`hidden py-2 pl-2 text-right font-mono sm:table-cell ${directionClass(c.mean_alpha_pct)}`}>
                      {signedPct(c.mean_alpha_pct, 2)}
                    </td>
                    <td className="py-2 pl-2 text-right font-mono">{c.weight.toFixed(2)}×</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
            {data.channels.length > MAX_CHANNELS
              ? `The ${MAX_CHANNELS} most-judged of ${data.channels.length} sources, whatever their record. `
              : "Every source with a judged call, most-judged first. "}
            A weight of 1.00× is neutral, and a short record stays close to it. Linked sources open to their individual calls.
          </p>
        </>
      ))}
    </Section>
  );
}

async function loadStories(): Promise<Story[]> {
  const { items } = await getAlerts({ kind: "story", limit: 50 });
  const seen = new Set<string>();
  const stories: Story[] = [];
  // Newest first, and only dropped when there is no close to report yet. Never
  // filtered or sorted by the size of the move, which would be cherry-picking.
  for (const { story } of items) {
    if (!story || story.price?.since_pct == null || seen.has(story.id)) continue;
    seen.add(story.id);
    stories.push(story);
  }
  return stories.slice(0, MAX_STORIES);
}

export function StoryEvidence() {
  const { data, error } = useEvidence(loadStories);
  return (
    <Section
      title="What did the stock do after the story broke?"
      intro="When several outlets pick up the same development, Murmur tracks the stock from the last close before the first report, on its own and against SPY."
      error={error}
      loading={!data}
    >
      {data && (data.length === 0 ? (
        <p className="text-sm text-muted-foreground">No spreading story has a close after it yet.</p>
      ) : (
        <>
          <ul className="divide-y divide-border">
            {data.map((s) => (
              <li key={s.id} className="space-y-1 py-3 first:pt-0">
                <p className="text-sm font-medium leading-snug">
                  <Link href={`/stocks/${s.ticker}`} className="mr-2 font-mono text-primary hover:underline">{s.ticker}</Link>
                  {s.headline}
                </p>
                <StoryPrice price={s.price} />
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
            The latest spreading stories with a price since, not the biggest moves. A move after a story isn&apos;t proof the
            story caused it.
          </p>
        </>
      ))}
    </Section>
  );
}
