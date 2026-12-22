/** The API serialises naive UTC datetimes ("2026-11-12T09:30:00") with no zone;
 *  `new Date()` would read that as local time and shift every timestamp. */
export function parseUtc(value: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
}

/** Many sources carry only a publish date, which arrives as midnight UTC. Those
 *  can't support hour-level claims, so callers fall back to whole days. */
export function isDayGranular(value: string): boolean {
  const d = parseUtc(value);
  return d.getUTCHours() === 0 && d.getUTCMinutes() === 0 && d.getUTCSeconds() === 0;
}

export function formatDay(value: string, opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" }): string {
  return parseUtc(value).toLocaleDateString(undefined, { timeZone: "UTC", ...opts });
}

/** "Nov 12" for day-granular stamps, "Nov 12, 9:30 AM" when the time is real. */
export function formatStamp(value: string): string {
  if (isDayGranular(value)) return formatDay(value);
  return parseUtc(value).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** How long a story took to reach three outlets, mirroring the backend wording. */
export function spreadPhrase(firstSeen: string, hours: number | null): string | null {
  if (hours == null) return null;
  if (isDayGranular(firstSeen)) {
    const days = Math.floor(hours / 24);
    return days === 0 ? "the same day" : days === 1 ? "by the next day" : `within ${days} days`;
  }
  if (hours < 1) return "within the hour";
  if (hours < 24) return `within ${Math.round(hours)}h`;
  const days = Math.round(hours / 24);
  return `within ${days} day${days === 1 ? "" : "s"}`;
}

/** Same cut-offs the rest of the app uses: 0.5 earns the "new" tag in the stocks
 *  table, and below 0.3 the backend's crowding signal treats coverage as an echo. */
export function noveltyLevel(novelty: number | null): "high" | "medium" | "low" | null {
  if (novelty == null) return null;
  return novelty >= 0.5 ? "high" : novelty >= 0.3 ? "medium" : "low";
}

export function signedPct(value: number | null | undefined, digits = 1): string {
  if (value == null) return "—";
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(digits)}%`;
}

export function directionClass(value: number | null | undefined): string {
  if (value == null || value === 0) return "text-muted-foreground";
  return value > 0 ? "text-up" : "text-down";
}

export function relativeTime(value: string): string {
  // A bare date can't honestly be "8h ago".
  if (isDayGranular(value)) return formatDay(value);
  const diff = Math.floor((Date.now() - parseUtc(value).getTime()) / 1000);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)}d ago`;
  return formatDay(value);
}
