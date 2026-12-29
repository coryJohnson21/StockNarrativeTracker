import type { Stage, Tone } from "@/types";
import { STAGE_HELP, changedFrom, isStage, stageColor, stageLabel, toneColor, toneText } from "@/lib/stages";

/** Stage, tone and last week's stage, stacked. Used by the stocks list and watchlist. */
export function StageCell({ stage, previous, tone, children }: {
  stage?: Stage | null;
  previous?: Stage | null;
  tone?: Tone | null;
  children?: React.ReactNode;
}) {
  const from = changedFrom(previous, stage);
  if (!isStage(stage)) return <span className="text-[13px] text-muted-foreground">—</span>;
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5" title={STAGE_HELP[stage]}>
        <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: stageColor(stage) }} />
        <span className="text-[13px] font-medium" style={{ color: stageColor(stage) }}>{stageLabel(stage)}</span>
        {children}
      </div>
      {stage !== "quiet" && (
        <div className="ml-3 mt-0.5 text-[11.5px]" style={{ color: toneColor(tone) }}>{toneText(tone)}</div>
      )}
      {from && <div className="ml-3 text-[11.5px] text-[#7c7c82]">was {stageLabel(from)}</div>}
    </div>
  );
}
