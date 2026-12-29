import type { SignalTransition, Source, StockTrending, StockSearchResult, ThemeTrending, DashboardStats, Mention, StockFiling, SP500Company, StockProfile, ThemeProfile, ThemeIndex, WatchlistItem, WatchlistRange, PodcastFeed, PodcastFeedDetail, PodcastSearchResult, YoutubeChannelResolution, RedditFeed, RedditFeedDetail, RedditOverview, ResearchStatus, BacktestResult, SourceReliability, ChannelTrackRecord, RecentInsiderTrades, InsiderOverview, XFeed, XFeedDetail, XFeedKind, XOverview, XStatus, XDigest, XDigestDay, FilingFeed, PeriodicForm, StockStories, StoryFeedResponse, DailySummary, AlertList, AlertKind, AlertScope, UnreadCounts, OnboardingOptions, OnboardingResult, OnboardingBackfill } from "@/types";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `API error ${res.status}`);
  }
  // A 204 carries no body, so parsing it as JSON throws and turns a successful
  // DELETE into a rejected promise -- callers then treat the success as a failure.
  if (res.status === 204 || res.headers.get("content-length") === "0") {
    return undefined as T;
  }
  return res.json();
}

// --- Early access ---

export async function requestEarlyAccess(email: string): Promise<void> {
  await apiFetch("/api/early-access", { method: "POST", body: JSON.stringify({ email }) });
}

// --- Ingest ---

export async function ingestYouTube(url: string): Promise<Source> {
  return apiFetch<Source>("/api/ingest/youtube", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export async function ingestTranscript(data: {
  title: string;
  content: string;
  channel?: string;
  source_type?: string;
}): Promise<Source> {
  return apiFetch<Source>("/api/ingest/transcript", {
    method: "POST",
    body: JSON.stringify({ source_type: "upload", ...data }),
  });
}

// --- SEC ---

export async function getFilings(params: {
  form?: PeriodicForm;
  ticker?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<FilingFeed> {
  const qs = new URLSearchParams();
  if (params.form) qs.set("form", params.form);
  if (params.ticker) qs.set("ticker", params.ticker);
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.offset) qs.set("offset", String(params.offset));
  const q = qs.toString();
  return apiFetch(`/api/sec/filings${q ? `?${q}` : ""}`);
}

export async function getSP500List(): Promise<{ companies: SP500Company[]; total: number }> {
  return apiFetch("/api/sec/sp500");
}

export async function scanSecTicker(
  ticker: string
): Promise<{ ticker: string; new_sources: string[]; count: number }> {
  return apiFetch(`/api/sec/scan/${ticker}`, { method: "POST" });
}

// --- Sources ---

export async function getSources(params?: {
  status?: string;
  limit?: number;
  offset?: number;
}): Promise<{ sources: Source[]; total: number }> {
  const q = new URLSearchParams();
  if (params?.status) q.set("status", params.status);
  if (params?.limit) q.set("limit", String(params.limit));
  if (params?.offset) q.set("offset", String(params.offset));
  return apiFetch(`/api/sources?${q}`);
}

export async function getSource(id: string): Promise<Source> {
  return apiFetch(`/api/sources/${id}`);
}

export async function deleteSource(id: string): Promise<void> {
  await apiFetch(`/api/sources/${id}`, { method: "DELETE" });
}

export interface SourceExtractions {
  source_id: string;
  summary?: string;
  calls: { ticker: string; call: string; price_target?: number; reasoning: string }[];
  stocks: { ticker: string; company: string; sentiment: number; context: string }[];
  themes: { name: string; sentiment: number; context: string }[];
}

export async function getSourceExtractions(id: string): Promise<SourceExtractions> {
  return apiFetch(`/api/sources/${id}/extractions`);
}

// --- Stocks ---

export type SourceCategory = "filing" | "media";
export type MediaChannel = "youtube" | "podcast" | "news" | "x";

export async function getTrendingStocks(params?: {
  limit?: number;
  offset?: number;
  min_score?: number;
  category?: SourceCategory;
  channel?: MediaChannel;
}): Promise<{ stocks: StockTrending[]; total: number }> {
  const q = new URLSearchParams();
  if (params?.limit) q.set("limit", String(params.limit));
  if (params?.offset) q.set("offset", String(params.offset));
  if (params?.min_score !== undefined) q.set("min_score", String(params.min_score));
  if (params?.category) q.set("category", params.category);
  if (params?.channel) q.set("channel", params.channel);
  return apiFetch(`/api/stocks/trending?${q}`);
}

export async function getStockSignalHistory(
  ticker: string,
  limit = 8
): Promise<{ ticker: string; history: SignalTransition[] }> {
  return apiFetch(`/api/stocks/${ticker}/signal-history?limit=${limit}`);
}

export async function searchStocks(q: string, limit = 8): Promise<{ stocks: StockSearchResult[] }> {
  if (!q.trim()) return { stocks: [] };
  return apiFetch(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=${limit}`);
}

export async function getStockProfile(ticker: string): Promise<StockProfile> {
  return apiFetch(`/api/stocks/${ticker}/profile`);
}

export async function getStockStories(ticker: string, days = 30, limit = 20): Promise<StockStories> {
  return apiFetch(`/api/stocks/${ticker}/stories?days=${days}&limit=${limit}`);
}

/** Top stories across every stock, most important first. */
export async function getDailySummary(): Promise<DailySummary> {
  return apiFetch("/api/summary/daily");
}

export async function getStoryFeed(days = 3, limit = 20): Promise<StoryFeedResponse> {
  return apiFetch(`/api/stories/feed?days=${days}&limit=${limit}`);
}

export type PriceRange = "1mo" | "3mo" | "6mo" | "1y" | "5y";

export async function getStockPriceHistory(
  ticker: string,
  range: PriceRange = "6mo"
): Promise<{ ticker: string; range: PriceRange; points: { date: string; close: number }[] }> {
  return apiFetch(`/api/stocks/${ticker}/price-history?range=${range}`);
}

export interface MentionHistoryPoint {
  date: string;
  mention_count: number;
  avg_sentiment: number;
}

export async function getStockMentionHistory(
  ticker: string,
  range: PriceRange = "6mo"
): Promise<{ ticker: string; range: PriceRange; points: MentionHistoryPoint[] }> {
  return apiFetch(`/api/stocks/${ticker}/mention-history?range=${range}`);
}

export async function getStockMentions(
  ticker: string,
  limit = 20,
  category?: SourceCategory
): Promise<{ ticker: string; company: string; mentions: Mention[] }> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (category) q.set("category", category);
  return apiFetch(`/api/stocks/${ticker}/mentions?${q}`);
}

export async function getStockFilings(ticker: string, limit = 10): Promise<{ filings: StockFiling[] }> {
  return apiFetch(`/api/stocks/${ticker}/filings?limit=${limit}`);
}

// --- Themes ---

export async function getTrendingThemes(params?: {
  limit?: number;
  offset?: number;
  min_score?: number;
  category?: SourceCategory;
  channel?: MediaChannel;
}): Promise<{ themes: ThemeTrending[]; total: number }> {
  const q = new URLSearchParams();
  if (params?.limit) q.set("limit", String(params.limit));
  if (params?.offset) q.set("offset", String(params.offset));
  if (params?.min_score !== undefined) q.set("min_score", String(params.min_score));
  if (params?.category) q.set("category", params.category);
  if (params?.channel) q.set("channel", params.channel);
  return apiFetch(`/api/themes/trending?${q}`);
}

export async function getThemeProfile(name: string): Promise<ThemeProfile> {
  return apiFetch(`/api/themes/${encodeURIComponent(name)}/profile`);
}

export async function getThemeIndex(name: string, days = 90): Promise<ThemeIndex> {
  return apiFetch(`/api/themes/${encodeURIComponent(name)}/index?days=${days}`);
}

export async function getThemeMentions(
  name: string,
  limit = 20,
  category?: SourceCategory
): Promise<{ theme: string; mentions: Mention[] }> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (category) q.set("category", category);
  return apiFetch(`/api/themes/${encodeURIComponent(name)}/mentions?${q}`);
}

export async function trackTheme(name: string): Promise<{ name: string; is_tracked: boolean }> {
  return apiFetch("/api/themes/track", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export async function untrackTheme(name: string): Promise<void> {
  await apiFetch(`/api/themes/track/${encodeURIComponent(name)}`, { method: "DELETE" });
}

// --- Watchlist ---

export async function getWatchlist(
  range: WatchlistRange = "7d"
): Promise<{ items: WatchlistItem[]; range: WatchlistRange }> {
  return apiFetch(`/api/watchlist?range=${range}`);
}

export async function addToWatchlist(
  ticker: string,
  range: WatchlistRange = "7d"
): Promise<WatchlistItem> {
  return apiFetch<WatchlistItem>(`/api/watchlist?range=${range}`, {
    method: "POST",
    body: JSON.stringify({ ticker }),
  });
}

export async function removeFromWatchlist(ticker: string): Promise<void> {
  await apiFetch(`/api/watchlist/${ticker}`, { method: "DELETE" });
}

// --- Podcast Feeds ---

export async function getPodcastFeeds(): Promise<{ feeds: PodcastFeed[] }> {
  return apiFetch("/api/podcasts");
}

export async function addPodcastFeed(data: {
  url: string;
  label: string;
  source_type?: string;
}): Promise<PodcastFeed> {
  return apiFetch<PodcastFeed>("/api/podcasts", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function getPodcastFeedDetail(id: string): Promise<PodcastFeedDetail> {
  return apiFetch(`/api/podcasts/${id}`);
}

export async function getPodcastFeedTrackRecord(id: string, horizon = 20): Promise<ChannelTrackRecord> {
  return apiFetch(`/api/podcasts/${id}/track-record?horizon=${horizon}`);
}

export async function removePodcastFeed(id: string): Promise<void> {
  await apiFetch(`/api/podcasts/${id}`, { method: "DELETE" });
}

export async function pollPodcastFeedNow(id: string): Promise<{ status: string; detail: string }> {
  return apiFetch(`/api/podcasts/${id}/poll`, { method: "POST" });
}

export async function pollAllPodcastFeedsNow(): Promise<{ status: string; detail: string }> {
  return apiFetch(`/api/podcasts/poll-all`, { method: "POST" });
}

export async function searchPodcasts(query: string): Promise<{ results: PodcastSearchResult[] }> {
  return apiFetch(`/api/podcasts/search?q=${encodeURIComponent(query)}`);
}

export async function resolveYoutubeChannel(url: string): Promise<YoutubeChannelResolution> {
  return apiFetch(`/api/podcasts/resolve-youtube-channel?url=${encodeURIComponent(url)}`);
}

// --- Onboarding ---

export async function getOnboardingOptions(): Promise<OnboardingOptions> {
  return apiFetch("/api/onboarding/options");
}

export async function startOnboarding(picks: {
  sectors: string[];
  tickers: string[];
}): Promise<OnboardingResult> {
  return apiFetch("/api/onboarding", { method: "POST", body: JSON.stringify(picks) });
}

export async function getOnboardingBackfill(jobId: string): Promise<OnboardingBackfill> {
  return apiFetch(`/api/onboarding/backfill/${jobId}`);
}

// --- Reddit Feeds ---

export async function getRedditFeeds(): Promise<{ feeds: RedditFeed[] }> {
  return apiFetch("/api/reddit");
}

export async function getRedditOverview(): Promise<RedditOverview> {
  return apiFetch("/api/reddit/overview");
}

export async function getRedditFeedDetail(id: string): Promise<RedditFeedDetail> {
  return apiFetch(`/api/reddit/${id}`);
}

export async function getRedditFeedTrackRecord(id: string, horizon = 20): Promise<ChannelTrackRecord> {
  return apiFetch(`/api/reddit/${id}/track-record?horizon=${horizon}`);
}

export async function addRedditFeed(subreddit: string): Promise<RedditFeed> {
  return apiFetch("/api/reddit", {
    method: "POST",
    body: JSON.stringify({ subreddit }),
  });
}

export async function removeRedditFeed(id: string): Promise<void> {
  await apiFetch(`/api/reddit/${id}`, { method: "DELETE" });
}

export async function pollRedditFeedNow(id: string): Promise<{ status: string; detail: string }> {
  return apiFetch(`/api/reddit/${id}/poll`, { method: "POST" });
}

export type IngestionPlatform = "reddit" | "x";

export async function setIngestionPaused(
  platform: IngestionPlatform,
  paused: boolean,
): Promise<{ platform: IngestionPlatform; paused: boolean }> {
  return apiFetch(`/api/${platform}/ingestion`, {
    method: "PUT",
    body: JSON.stringify({ paused }),
  });
}

// --- X Feeds ---

export async function getXFeeds(): Promise<{ feeds: XFeed[]; configured: boolean }> {
  return apiFetch("/api/x");
}

export async function getXOverview(): Promise<XOverview> {
  return apiFetch("/api/x/overview");
}

export async function getXStatus(): Promise<XStatus> {
  return apiFetch("/api/x/status");
}

export async function getXFeedDetail(id: string): Promise<XFeedDetail> {
  return apiFetch(`/api/x/${id}`);
}

export async function getXFeedTrackRecord(id: string, horizon = 20): Promise<ChannelTrackRecord> {
  return apiFetch(`/api/x/${id}/track-record?horizon=${horizon}`);
}

export async function addXFeed(
  value: string,
  kind: XFeedKind = "account",
  label?: string,
): Promise<XFeed> {
  return apiFetch("/api/x", {
    method: "POST",
    body: JSON.stringify({ kind, value, label }),
  });
}

export async function removeXFeed(id: string): Promise<void> {
  await apiFetch(`/api/x/${id}`, { method: "DELETE" });
}

export async function pollXFeedNow(id: string): Promise<{ status: string; detail: string }> {
  return apiFetch(`/api/x/${id}/poll`, { method: "POST" });
}

// --- X Daily Digest ---

export async function getXDigest(day?: string, generate = false): Promise<XDigest> {
  const q = new URLSearchParams();
  if (day) q.set("day", day);
  if (generate) q.set("generate", "true");
  const qs = q.toString();
  return apiFetch(`/api/x/digest${qs ? `?${qs}` : ""}`);
}

export async function getXDigestDays(): Promise<{ days: XDigestDay[] }> {
  return apiFetch("/api/x/digest/days");
}

export async function generateXDigest(day?: string, force = false): Promise<XDigest> {
  const q = new URLSearchParams();
  if (day) q.set("day", day);
  if (force) q.set("force", "true");
  const qs = q.toString();
  return apiFetch(`/api/x/digest/generate${qs ? `?${qs}` : ""}`, { method: "POST" });
}

// --- Dashboard ---

// --- Research ---

export async function getResearchStatus(): Promise<ResearchStatus> {
  return apiFetch("/api/research/status");
}

export async function refreshResearch(fullPrices = false): Promise<{ status: string; detail: string }> {
  return apiFetch(`/api/research/refresh?full_prices=${fullPrices}`, { method: "POST" });
}

export async function getBacktest(params: { horizon: number; buckets?: number; min_mentions_7d?: number }): Promise<BacktestResult> {
  const q = new URLSearchParams({
    horizon: String(params.horizon),
    buckets: String(params.buckets ?? 5),
    min_mentions_7d: String(params.min_mentions_7d ?? 1),
  });
  return apiFetch(`/api/research/backtest?${q}`);
}

export async function backfillMentionEmbeddings(): Promise<{ status: string; detail: string }> {
  return apiFetch("/api/research/backfill-embeddings", { method: "POST" });
}

export async function getSourceReliability(): Promise<{ channels: SourceReliability[] }> {
  return apiFetch("/api/research/reliability");
}

export async function recomputeSourceReliability(horizon = 20): Promise<{ channels: SourceReliability[] }> {
  return apiFetch(`/api/research/reliability/recompute?horizon=${horizon}`, { method: "POST" });
}

export async function getDashboardStats(): Promise<DashboardStats> {
  return apiFetch("/api/dashboard/stats");
}


// --- Insiders ---

export async function getRecentInsiderTrades(params?: {
  days?: number;
  limit?: number;
  includeInstitutions?: boolean;
}): Promise<RecentInsiderTrades> {
  const q = new URLSearchParams();
  if (params?.days) q.set("days", String(params.days));
  if (params?.limit) q.set("limit", String(params.limit));
  if (params?.includeInstitutions === false) q.set("include_institutions", "false");
  return apiFetch(`/api/insiders/recent?${q}`);
}

export async function getInsiderOverview(params?: {
  days?: number;
  includeInstitutions?: boolean;
}): Promise<InsiderOverview> {
  const q = new URLSearchParams();
  if (params?.days) q.set("days", String(params.days));
  if (params?.includeInstitutions === false) q.set("include_institutions", "false");
  return apiFetch(`/api/insiders/overview?${q}`);
}

// --- Notifications ---

export async function getAlerts(params: {
  scope?: AlertScope;
  kind?: AlertKind;
  unreadOnly?: boolean;
  limit?: number;
  before?: string;
} = {}): Promise<AlertList> {
  const qs = new URLSearchParams();
  if (params.scope) qs.set("scope", params.scope);
  if (params.kind) qs.set("kind", params.kind);
  if (params.unreadOnly) qs.set("unread_only", "true");
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.before) qs.set("before", params.before);
  const q = qs.toString();
  return apiFetch(`/api/alerts${q ? `?${q}` : ""}`);
}

export async function getUnreadAlertCount(): Promise<UnreadCounts> {
  return apiFetch("/api/alerts/unread-count");
}

export async function markAlertRead(id: string): Promise<UnreadCounts> {
  return apiFetch(`/api/alerts/${id}/read`, { method: "POST" });
}

export async function markAllAlertsRead(scope: AlertScope = "all"): Promise<UnreadCounts & { marked: number }> {
  return apiFetch(`/api/alerts/read-all?scope=${scope}`, { method: "POST" });
}
