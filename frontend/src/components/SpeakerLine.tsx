import type { Speaker } from "@/types";

/** "Jensen Huang, CEO, NVIDIA", tagged when an executive is speaking about their
 *  own company. */
export function SpeakerLine({ speaker }: { speaker?: Speaker | null }) {
  if (!speaker) return null;
  const who = [speaker.name, speaker.role, speaker.company].filter(Boolean).join(", ");
  return (
    <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground">
      <span>{who}</span>
      {speaker.first_hand && (
        <span
          title="An executive speaking about their own company"
          className="shrink-0 rounded-[2px] border border-primary/30 bg-primary/10 px-1.5 py-px font-mono text-[10px] uppercase tracking-wide text-primary"
        >
          first-hand
        </span>
      )}
    </p>
  );
}
