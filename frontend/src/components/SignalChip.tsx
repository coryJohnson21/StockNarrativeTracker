import type { Stage, Tone } from "@/types";
import { STAGE_HELP, isStage, stageColor, stageLabel, toneText } from "@/lib/stages";

/** One-line stage for dense tables; the tone is in the tooltip because those tables
 *  already have a sentiment column. */
export function SignalChip({ stage, tone }: { stage?: Stage | null; tone?: Tone | null }) {
  if (!isStage(stage)) return <span className="text-muted-foreground/40">·</span>;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap" title={`${STAGE_HELP[stage]} ${toneText(tone)}.`}>
      <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: stageColor(stage) }} aria-hidden="true" />
      <span className="text-foreground">{stageLabel(stage)}</span>
    </span>
  );
}
