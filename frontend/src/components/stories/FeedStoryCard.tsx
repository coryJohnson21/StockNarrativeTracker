"use client";

import Link from "next/link";
import { Fragment, useState } from "react";
import { ChevronRight, ExternalLink } from "lucide-react";
import { cn, formatSentiment } from "@/lib/utils";
import {
  directionClass,
  formatDay,
  formatStamp,
  noveltyLevel,
  parseUtc,
  relativeTime,
  signedPct,
  spreadPhrase,
} from "@/lib/stories";
import type { FeedStory } from "@/types";

const INLINE_OUTLETS = 4;

/** The stock's move since the story broke, net of SPY when that's known. */
function PriceMove({ story }: { story: FeedStory }) {
  const { price } = story;
  const excess = price?.since_excess_pct;
  const move = excess ?? price?.since_pct;
  if (!price || move == null) return null;
  return (
    <p
      className="shrink-0 text-xs text-muted-foreground"
      title={`Since the last close before the first report, through ${formatDay(price.as_of)}`}
    >
      <span className={cn("text-sm font-medium tabular-nums", directionClass(move))}>{signedPct(move)}</span>{" "}
      {excess != null ? "vs SPY" : "since first report"}
    </p>
  );
}

/** "Spread to 4 outlets within 6h · High novelty". Says nothing for a single outlet
 *  with no novelty score: the source line already names it. */
function Reach({ story }: { story: FeedStory }) {
  const spread = spreadPhrase(story.first_seen, story.spread_hours);
  const novelty = noveltyLevel(story.novelty);
  const parts: React.ReactNode[] = [];
  if (story.channel_count > 1) {
    parts.push(`Spread to ${story.channel_count} outlets${spread ? ` ${spread}` : ""}`);
  }
  if (novelty) {
    parts.push(
      <span title={`Novelty ${story.novelty!.toFixed(2)}: how different this is from earlier coverage of ${story.ticker}`}>
        {novelty[0].toUpperCase() + novelty.slice(1)} novelty
      </span>
    );
  }
  if (parts.length === 0) return null;
  return (
    <p className="text-[13px] text-muted-foreground">
      {parts.map((part, i) => (
        <Fragment key={i}>
          {i > 0 && " · "}
          {part}
        </Fragment>
      ))}
    </p>
  );
}

/** How the coverage reads. A dot and a word, so it doesn't compete with the price
 *  move, and "tone" because the two often disagree. */
function Tone({ score }: { score: number }) {
  const dot = score >= 20 ? "bg-up" : score > -20 ? "bg-muted-foreground/60" : "bg-down";
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5">
      <span className={cn("h-1.5 w-1.5 rounded-full", dot)} aria-hidden="true" />
      {formatSentiment(score).replace(" B", " b")} tone
    </span>
  );
}

/** Outlet names at a glance; expands to each source with its link. */
function StorySources({ story }: { story: FeedStory }) {
  const [open, setOpen] = useState(false);
  const { channels, sources } = story;
  const hidden = story.channel_count - Math.min(channels.length, INLINE_OUTLETS);
  const unlisted = story.source_count - sources.length;

  return (
    <div className="min-w-0">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex max-w-full items-start gap-1 text-left hover:text-foreground"
      >
        <ChevronRight className={cn("mt-0.5 h-3 w-3 shrink-0 transition-transform", open && "rotate-90")} />
        <span className="min-w-0 break-words">
          <span className="sr-only">Sources: </span>
          {channels.slice(0, INLINE_OUTLETS).join(", ")}
          {hidden > 0 && ` +${hidden} more`}
        </span>
      </button>
      {open && (
        <ol className="mt-2 space-y-1.5 border-l border-border pl-3">
          {sources.map((s, i) => {
            const label = s.title || s.channel || s.type || "Untitled source";
            return (
              <li key={i} className="break-words">
                <span className="tabular-nums">{formatStamp(s.mentioned_at)}</span>
                {s.title && s.channel && <span> · {s.channel}</span>}
                <div className="text-foreground/85">
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noreferrer" className="hover:text-primary">
                      {label} <ExternalLink className="inline h-3 w-3" />
                    </a>
                  ) : (
                    label
                  )}
                </div>
              </li>
            );
          })}
          {unlisted > 0 && <li>+{unlisted} more</li>}
        </ol>
      )}
    </div>
  );
}

/** One story in the dashboard feed. The stock page's StoryCard is a row that
 *  assumes you know the ticker; this one stands alone. */
export function FeedStoryCard({ story }: { story: FeedStory }) {
  const href = `/stocks/${story.ticker}`;
  return (
    <article className="flex h-full flex-col rounded-xl border border-border/60 bg-card p-5 transition-colors hover:border-border">
      <div className="flex items-baseline justify-between gap-3">
        <p className="min-w-0 truncate text-[13px] text-muted-foreground">
          <Link href={href} className="font-medium text-foreground hover:text-primary">
            {story.ticker}
          </Link>
          {story.company_name && <span className="ml-2">{story.company_name}</span>}
        </p>
        <PriceMove story={story} />
      </div>

      <h3 className="mt-3 text-[17px] font-medium leading-snug tracking-tight">
        <Link href={href} className="hover:text-primary">
          {story.headline}
        </Link>
      </h3>

      <div className="mb-5 mt-2 space-y-2">
        {story.takeaways.map((t) => (
          <p key={t} className="text-sm leading-relaxed text-foreground/70">
            {t}
          </p>
        ))}
        <Reach story={story} />
      </div>

      <div className="mt-auto flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-t border-border/60 pt-3 text-xs text-muted-foreground">
        <StorySources story={story} />
        <div className="flex shrink-0 items-center gap-3">
          {story.kind === "commentary" && (
            <span title="Opinion, outlook or analysis with no new fact">Commentary</span>
          )}
          <Tone score={story.avg_sentiment} />
          <time
            dateTime={parseUtc(story.last_seen).toISOString()}
            title={`Latest coverage ${formatStamp(story.last_seen)}`}
          >
            {relativeTime(story.last_seen)}
          </time>
        </div>
      </div>
    </article>
  );
}
