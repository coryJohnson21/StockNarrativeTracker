export type Evidence = "none" | "noise" | "suggestive" | "significant";

/** How much weight a t-stat over per-day ICs can bear. Shared so the Research and
 *  About pages can never call the same number by different names. */
export function evidenceLevel(t: number | null): Evidence {
  if (t === null) return "none";
  const a = Math.abs(t);
  if (a >= 2.5) return "significant";
  if (a >= 1.5) return "suggestive";
  return "noise";
}

/** Source types pulled from the product; mirrors EXCLUDED_SOURCE_TYPES in the
 *  backend's services/momentum.py. */
const EXCLUDED_SOURCE_TYPES = new Set(["reddit", "wallstreetbets", "r/wallstreetbets", "r/stocks"]);

export function isExcludedSourceType(type: string | null): boolean {
  return type !== null && EXCLUDED_SOURCE_TYPES.has(type.toLowerCase());
}
