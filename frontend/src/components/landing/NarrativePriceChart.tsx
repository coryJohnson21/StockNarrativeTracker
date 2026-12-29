"use client";

import { useState } from "react";
import { directionClass, formatDay, signedPct } from "@/lib/stories";
import { CHART_STORIES, HORIZON, type ChartStory } from "./data";

const W = 560;
const PRICE_H = 190;
const MENTIONS_TOP = 214;
const H = 280;

function linePath(points: [number, number][]): string {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
}

function Plot({ story }: { story: ChartStory }) {
  const { series } = story;
  const x = (i: number) => 6 + (i / (series.length - 1)) * (W - 12);

  const values = series.map((p) => p.excess);
  const max = Math.max(...values);
  const min = Math.min(...values);
  const y = (v: number) => 22 + ((max - v) / (max - min)) * (PRICE_H - 34);

  const peak = Math.max(...series.map((p) => p.mentions));
  const my = (v: number) => H - (v / peak) * (H - MENTIONS_TOP);

  const brokeAt = series.findIndex((p) => p.date >= story.date);
  const bx = x(brokeAt);
  const by = y(series[brokeAt].excess);
  const price = linePath(series.map((p, i) => [x(i), y(p.excess)]));
  const mentions = linePath(series.map((p, i) => [x(i), my(p.mentions)]));

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" aria-hidden="true">
      <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="hsl(var(--border))" strokeDasharray="3 4" />
      <line x1={bx} x2={bx} y1={8} y2={H} stroke="hsl(var(--primary))" strokeOpacity={0.45} />

      <path d={`${mentions}L${x(series.length - 1)},${H}L${x(0)},${H}Z`} className="landing-fade" fill="var(--stage-building)" fillOpacity={0.14} />
      <path d={mentions} pathLength={1} className="landing-draw" fill="none" stroke="var(--stage-building)" strokeWidth={1.5} />
      <path d={price} pathLength={1} className="landing-draw" fill="none" stroke="hsl(var(--foreground))" strokeWidth={2} strokeLinejoin="round" />

      <circle cx={bx} cy={by} r={5} fill="hsl(var(--primary))" className="landing-beacon" />
      <circle cx={bx} cy={by} r={4.5} fill="hsl(var(--primary))" stroke="hsl(var(--card))" strokeWidth={2} />
    </svg>
  );
}

export function NarrativePriceChart() {
  const [active, setActive] = useState(0);
  const story = CHART_STORIES[active];
  const last = story.series[story.series.length - 1];

  return (
    <figure className="min-w-0 rounded-md border border-border bg-card">
      <div role="group" aria-label="Choose a story" className="flex border-b border-border">
        {CHART_STORIES.map((s, i) => (
          <button
            key={s.tab}
            type="button"
            aria-pressed={i === active}
            onClick={() => setActive(i)}
            className={`min-h-[44px] flex-1 border-b-2 px-2 text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring ${
              i === active
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {s.tab}
          </button>
        ))}
      </div>

      <div className="p-4 sm:p-5">
        <div className="flex items-start justify-between gap-4" aria-live="polite">
          {/* Room for a two-line headline, so switching never moves the chart. */}
          <div className="min-h-[84px] min-w-0 sm:min-h-[64px]">
            <p className="text-[15px] font-medium leading-snug">{story.headline}</p>
            <p className="mt-1 text-[12px] text-muted-foreground">
              <span className="font-mono text-foreground">{story.ticker}</span> · Story broke {formatDay(story.date)}
            </p>
          </div>
          <div className="shrink-0 text-right">
            <p className={`font-mono text-[22px] leading-tight tabular-nums ${directionClass(story.excess)}`}>
              {signedPct(story.excess)}
            </p>
            <p className="text-[12px] text-muted-foreground">vs SPY, {HORIZON} days</p>
          </div>
        </div>

        <div className="mt-4">
          {/* Remounting on switch replays the draw-in once. */}
          <Plot key={story.tab} story={story} />
        </div>

        <div className="mt-2 flex justify-between font-mono text-[11px] text-muted-foreground" aria-hidden="true">
          <span>{formatDay(story.series[0].date)}</span>
          <span>{formatDay(last.date)}</span>
        </div>
        <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-muted-foreground">
          <li className="flex items-center gap-2"><span className="h-0.5 w-4 bg-foreground" />Price net of SPY</li>
          <li className="flex items-center gap-2"><span className="h-0.5 w-4" style={{ background: "var(--stage-building)" }} />Mentions, trailing 7 days</li>
          <li className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-primary" />Story broke</li>
        </ul>
      </div>
      <figcaption className="border-t border-border px-4 py-3 text-[12px] leading-relaxed text-muted-foreground sm:px-5">
        Real past stories, picked as examples. Some beat SPY and some didn&apos;t.
      </figcaption>
    </figure>
  );
}
