import { formatDay } from "@/lib/stories";
import { HORIZON, STORIES, sourceLabel } from "./data";
import { ExcessBadge } from "./ExcessBadge";

function Items({ copy = false }: { copy?: boolean }) {
  return (
    <ul aria-hidden={copy || undefined} className={`flex shrink-0 ${copy ? "motion-reduce:hidden" : ""}`}>
      {STORIES.map((s) => (
        <li
          key={`${s.ticker}-${s.date}`}
          className="flex items-center gap-3 whitespace-nowrap border-r border-border px-6 text-[13px]"
        >
          <span className="font-mono text-[11px] uppercase text-muted-foreground">
            {sourceLabel(s.source)} · {formatDay(s.date)}
          </span>
          <span className="text-foreground">{s.headline}</span>
          <span className="font-mono text-[12px] font-semibold">${s.ticker}</span>
          {s.momentum !== null && (
            <span className="font-mono text-[12px] text-muted-foreground">Momentum {s.momentum}/100</span>
          )}
          <ExcessBadge value={s.excess} />
        </li>
      ))}
    </ul>
  );
}

/** Two identical copies slide left by exactly one copy's width, so the loop has no
 *  seam. With reduced motion it becomes a plain horizontal scroller. */
export function StoryMarquee() {
  return (
    <section aria-label="Recent stories" className="border-b border-border py-5">
      <p className="mx-auto max-w-[1120px] px-6 text-[12px] text-muted-foreground">
        Recent stories, beats and misses. Returns are net of SPY, {HORIZON} trading days after each story broke.
      </p>
      <div className="marquee-fade group mt-4 overflow-hidden motion-reduce:overflow-x-auto">
        <div className="flex w-max animate-marquee group-hover:[animation-play-state:paused] motion-reduce:animate-none">
          <Items />
          <Items copy />
        </div>
      </div>
    </section>
  );
}
