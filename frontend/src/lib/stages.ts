import type { Stage, Tone } from "@/types";

/** The narrative life cycle, in order. A sequence, not a ranking: moving from
 *  Crowded to Fading is not a downgrade, so transitions are never drawn as up or
 *  down. Mirrors backend/app/services/stages.py. */
export const STAGES: Stage[] = ["emerging", "building", "crowded", "steady", "fading", "quiet"];

export const STAGE_COLOR: Record<Stage, string> = {
  emerging: "var(--stage-emerging)",
  building: "var(--stage-building)",
  crowded: "var(--stage-crowded)",
  steady: "var(--stage-steady)",
  fading: "var(--stage-fading)",
  quiet: "var(--stage-quiet)",
};

export const STAGE_HELP: Record<Stage, string> = {
  emerging: "First covered in the last 30 days, by at least two sources.",
  building: "Mentions are running above their recent pace.",
  crowded: "Heavy, one-sided coverage repeating the same points.",
  steady: "Mentions are in line with their recent pace.",
  fading: "Mentions are running below their recent pace.",
  quiet: "Little or no coverage in the last 30 days.",
};

const TONE_COLOR: Record<Tone, string> = {
  positive: "var(--up-c)",
  mixed: "hsl(var(--muted-foreground))",
  negative: "var(--down-c)",
};

export function isStage(v?: string | null): v is Stage {
  return !!v && v in STAGE_COLOR;
}

export function stageLabel(s: Stage): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function stageColor(s?: string | null): string {
  return isStage(s) ? STAGE_COLOR[s] : "hsl(var(--muted-foreground))";
}

/** The tone in words. Below three mentions from two sources there isn't one. */
export function toneText(tone?: Tone | null): string {
  return tone ? `${tone.charAt(0).toUpperCase()}${tone.slice(1)} tone` : "Not enough data";
}

export function toneColor(tone?: Tone | null): string {
  return tone ? TONE_COLOR[tone] : "hsl(var(--muted-foreground))";
}

/** The stage a week ago, when it was different. */
export function changedFrom(previous?: Stage | null, current?: Stage | null): Stage | null {
  return previous && current && previous !== current ? previous : null;
}
