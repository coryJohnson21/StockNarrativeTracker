"use client";

import Link from "next/link";
import { Fragment, useState } from "react";
import { ChevronRight, ExternalLink } from "lucide-react";
import { SentimentBadge } from "@/components/SentimentBadge";
import { cn } from "@/lib/utils";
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
import { StoryKindTag } from "./StoryCard";
import type { FeedStory } from "@/types";

const INLINE_OUTLETS = 4;

/** "Spread to 4 outlets within 6h · NVDA +3.2% vs SPY · novelty high". Anything
 *  unmeasured is left out rather than shown as a zero. */
function WhyItMatters({ story }: { story: FeedStory }) {
  const spread = spreadPhrase(story.first_seen, story.spread_hours);
  const { price } = story;
  const excess = price?.since_excess_pct;
  const move = excess ?? price?.since_pct;
  const novelty = noveltyLevel(story.novelty);

  const parts: React.ReactNode[] = [
    story.channel_count > 1 ? (
      <>
        Spread to <span className="font-mono tabular-nums">{story.channel_count}</span> outlets{spread && ` ${spread}`}
      </>
    ) : (
      "One outlet so far"
    ),
  ];
  if (price && move != null) {
    parts.push(
      <span title={`Since the last close before the first report, through ${formatDay(price.as_of)}`}>
        <span className="font-mono">{story.ticker}</span>{" "}
        <span className={cn("font-mono font-medium tabular-nums", directionClass(move))}>{signedPct(move)}</span>
        {excess != null ? " vs SPY" : " since first report"}
      </span>
    );
  }
  if (novelty) {
    parts.push(
      <span title={`Novelty ${story.novelty!.toFixed(2)}: how different this is from earlier coverage of ${story.ticker}`}>
        novelty {novelty}
      </span>
    );
  }

  return (
    <div className="border-l-2 border-primary/60 pl-2.5">
      <p className="text-[10px] uppercase tracking-wide text-primary">Why it matters</p>
      <p className="text-[13px] leading-snug text-foreground/90">
        {parts.map((part, i) => (
          <Fragment key={i}>
            {i > 0 && <span className="text-muted-foreground"> · </span>}
            {part}
          </Fragment>
        ))}
      </p>
    </div>
  );
}

/** Outlet names at a glance; expands to each source with its link. */
function StorySources({ story }: { story: FeedStory }) {
  const [open, setOpen] = useState(false);
  const { channels, sources } = story;
  const hidden = story.channel_count - Math.min(channels.length, INLINE_OUTLETS);
  const unlisted = story.source_count - sources.length;

  return (
    <div className="min-w-0 text-xs text-muted-foreground">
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
                <span className="font-mono tabular-nums">{formatStamp(s.mentioned_at)}</span>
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
    <article className="flex h-full flex-col gap-3 rounded-sm border border-border bg-card p-4">
      <div className="flex items-center gap-2">
        <Link href={href} className="shrink-0 font-mono text-[13px] font-bold hover:text-primary">
          {story.ticker}
        </Link>
        <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{story.company_name}</span>
        <StoryKindTag kind={story.kind} />
        <time
          dateTime={parseUtc(story.last_seen).toISOString()}
          title={`Latest coverage ${formatStamp(story.last_seen)}`}
          className="shrink-0 font-mono text-[11px] text-muted-foreground"
        >
          {relativeTime(story.last_seen)}
        </time>
      </div>

      <h3 className="text-[15px] font-semibold leading-snug">
        <Link href={href} className="hover:text-primary">
          {story.headline}
        </Link>
      </h3>

      {story.takeaways.length > 0 && (
        <ul className="list-disc space-y-1 pl-4 text-[13px] leading-snug text-foreground/85 marker:text-muted-foreground">
          {story.takeaways.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}

      <WhyItMatters story={story} />

      <div className="mt-auto flex items-start justify-between gap-3">
        <StorySources story={story} />
        <div className="shrink-0">
          <SentimentBadge score={story.avg_sentiment} />
        </div>
      </div>
    </article>
  );
}
