import raw from "./stories.json";

export interface SeriesPoint {
  date: string;
  /** Return since the last close before the story broke, minus SPY's, in points. */
  excess: number;
  /** Mentions of the stock over the trailing seven days. */
  mentions: number;
}

export interface LandingStory {
  ticker: string;
  headline: string;
  source: string;
  date: string;
  outlets: number;
  momentum: number | null;
  excess: number;
  tab?: string;
  series?: SeriesPoint[];
}

/** Real past stories with their real outcomes, exported from the database by
 *  backend/export_landing_stories.py. Baked in rather than fetched so the public
 *  page renders instantly and doesn't depend on the API. */
export const STORIES = raw.stories as LandingStory[];
export const HORIZON = raw.horizon;

export type ChartStory = LandingStory & { tab: string; series: SeriesPoint[] };
export const CHART_STORIES = STORIES.filter((s): s is ChartStory => !!s.tab && !!s.series);

export function sourceLabel(source: string): string {
  return source === "youtube" ? "Video" : source === "x" ? "X" : source;
}
