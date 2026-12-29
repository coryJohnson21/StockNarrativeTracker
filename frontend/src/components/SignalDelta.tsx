import type { Stage } from "@/types";
import { changedFrom, stageLabel } from "@/lib/stages";

/** Last week's stage, shown only when it differs. No arrow: stages are a life cycle,
 *  so a change is neither an improvement nor a decline. */
export function SignalDelta({ current, previous }: { current?: Stage | null; previous?: Stage | null }) {
  const from = changedFrom(previous, current);
  if (!from) return <span className="text-muted-foreground/40" title="Same stage as a week ago.">·</span>;
  return <span className="whitespace-nowrap text-[11px] text-muted-foreground">was {stageLabel(from)}</span>;
}
