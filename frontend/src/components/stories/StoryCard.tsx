"use client";

import { useState } from "react";
import { ChevronRight, ExternalLink } from "lucide-react";
import { SentimentBadge } from "@/components/SentimentBadge";
import { SpeakerLine } from "@/components/SpeakerLine";
import { cn } from "@/lib/utils";
import { directionClass, formatDay, formatStamp, signedPct, spreadPhrase } from "@/lib/stories";
import type { Story, StoryKind, StoryMember, StoryPriceReaction } from "@/types";

export function StoryKindTag({ kind }: { kind: StoryKind | null }) {
  if (!kind) return null;
  return (
    <span
      title={
        kind === "event"
          ? "A discrete, datable development"
          : "Opinion, outlook or analysis with no new fact"
      }
      className={cn(
        "shrink-0 rounded-[2px] border px-1.5 py-px font-mono text-[10px] uppercase tracking-wide",
        kind === "event"
          ? "border-primary/30 bg-primary/10 text-primary"
          : "border-border text-muted-foreground"
      )}
    >
      {kind}
    </span>
  );
}

/** Who broke it, how far it travelled and how fast. */
export function StorySpread({ story }: { story: Story }) {
  const phrase = spreadPhrase(story.first_seen, story.hours_to_spread);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <span>
        First reported by <span className="text-foreground">{story.first_source.channel}</span> · {formatStamp(story.first_seen)}
      </span>
      <span>
        {story.channel_count} outlet{story.channel_count === 1 ? "" : "s"} · {story.mention_count} mention
        {story.mention_count === 1 ? "" : "s"}
      </span>
      {phrase && <span className="text-foreground/80">reached 3 outlets {phrase}</span>}
    </div>
  );
}

/** The stock's move since the story broke, and net of SPY. */
export function StoryPrice({ price }: { price: StoryPriceReaction | null }) {
  if (!price) return null;
  if (price.since_pct == null) {
    return (
      <p className="text-xs text-muted-foreground">
        No close since it broke yet (prices through {formatDay(price.as_of)}).
      </p>
    );
  }
  return (
    <p className="text-xs text-muted-foreground tabular-nums">
      Since first report{" "}
      <span className={cn("font-medium", directionClass(price.since_pct))}>{signedPct(price.since_pct)}</span>
      {price.since_excess_pct != null && (
        <>
          {" "}(<span className={directionClass(price.since_excess_pct)}>{signedPct(price.since_excess_pct)}</span> vs SPY)
        </>
      )}
      {price.trading_days > 1 && price.day1_pct != null && (
        <>
          {" "}· first day <span className={directionClass(price.day1_pct)}>{signedPct(price.day1_pct)}</span>
        </>
      )}
      <span className="text-muted-foreground/70"> · through {formatDay(price.as_of)}</span>
    </p>
  );
}

function CoverageList({ members, total }: { members: StoryMember[]; total: number }) {
  return (
    <ol className="mt-2 space-y-2 border-l border-border pl-3">
      {members.map((m, i) => (
        <li key={i} className="text-xs">
          <div className="flex flex-wrap items-center gap-x-2 text-muted-foreground">
            <span className="font-mono tabular-nums">{formatStamp(m.mentioned_at)}</span>
            <span className="text-foreground">{m.channel}</span>
            {m.url && (
              <a
                href={m.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-0.5 hover:text-foreground"
                title={m.title ?? undefined}
              >
                source <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>
          <SpeakerLine speaker={m.speaker} />
          {m.context && <p className="mt-0.5 leading-snug text-foreground/85">{m.context}</p>}
        </li>
      ))}
      {total > members.length && (
        <li className="text-xs text-muted-foreground">+{total - members.length} more</li>
      )}
    </ol>
  );
}

export function StoryCoverageToggle({ story }: { story: Story }) {
  const [open, setOpen] = useState(false);
  if (story.members.length === 0) return null;
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
      >
        <ChevronRight className={cn("h-3 w-3 transition-transform", open && "rotate-90")} />
        Coverage timeline
      </button>
      {open && <CoverageList members={story.members} total={story.mention_count} />}
    </div>
  );
}

/** One story as a row on the stock page. */
export function StoryCard({ story }: { story: Story }) {
  // An executive speaking is worth seeing without opening the timeline.
  const executive = story.members.find((m) => m.speaker?.first_hand)?.speaker;
  return (
    <li className="flex gap-3 py-3 text-sm first:pt-0 last:pb-0">
      <div className="w-14 shrink-0 text-center">
        <div className="text-lg font-semibold leading-none tabular-nums">{story.mention_count}</div>
        <div className="mt-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
          {story.mention_count === 1 ? "mention" : "mentions"}
        </div>
      </div>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex items-start gap-2">
          <p className="font-medium leading-snug">{story.headline}</p>
          <StoryKindTag kind={story.kind} />
        </div>
        <SpeakerLine speaker={executive} />
        <StorySpread story={story} />
        <StoryPrice price={story.price} />
        <StoryCoverageToggle story={story} />
      </div>
      <div className="shrink-0">
        <SentimentBadge score={story.avg_sentiment} />
      </div>
    </li>
  );
}
