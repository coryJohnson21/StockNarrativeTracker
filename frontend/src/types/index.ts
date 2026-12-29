export interface Source {
  id: string;
  type: "youtube" | "upload" | "earnings_call" | "10-K" | "10-Q" | "8-K" | "podcast" | "news" | "reddit" | "twitter" | "x";
  url?: string;
  title?: string;
  channel?: string;
  published_at?: string;
  duration_seconds?: number;
  status: "pending" | "processing" | "completed" | "failed";
  error_message?: string;
  source_metadata?: { ticker?: string; cik?: string; accession_number?: string; is_exhibit?: boolean };
  created_at: string;
  updated_at: string;
}

export interface SP500Company {
  ticker: string;
  company: string;
  sector: string;
  cik: string;
}

export interface StockTrending {
  id: string;
  ticker: string;
  company_name?: string;
  sector?: string;
  score: number;
  mention_count: number;
  mention_count_7d: number;
  mention_count_30d: number;
  mention_growth_rate: number;
  avg_sentiment: number;
  unique_sources: number;
  ai_summary?: string;
  is_public?: boolean;
  /** Whether the ticker resolves to a real tradeable security. "unknown" = no such
   *  symbol (a private company or a bad extraction); "mismatch" = resolves to an
   *  index/ECN quote rather than the company named. null = never checked. */
  symbol_status?: SymbolStatus | null;
  label?: string;
  previous_label?: string;
  stage?: Stage | null;
  /** The stage a week ago. */
  previous_stage?: Stage | null;
  /** Null when there is too little recent coverage to say. */
  tone?: Tone | null;
  confidence?: Confidence;
  current_price?: number;
  market_cap?: number;
  novelty_7d?: number | null;
  /** Wilder's 14-period RSI on daily closes, 0-100. Null when price history is too short. */
  rsi_14?: number | null;
  /** Percent change between the last two stored daily closes. Null when fewer than
   *  two closes exist. Close-to-close, not intraday. */
  day_change_pct?: number | null;
  /** Daily mention counts over the trailing 7 days, oldest first, zero-filled.
   *  Null when the stock had no mentions in the window. */
  mention_spark_7d?: number[] | null;
  /** Themes most co-mentioned with this stock, strongest first. */
  themes?: string[];
  /** One sentence on why the stock is being talked about: the generated summary
   *  when one exists, otherwise a real extracted mention. Null when neither. */
  summary?: string | null;
  /** Mentions split into the buckets the source-mix bar shows. */
  source_mix?: { filings: number; media: number } | null;
  /** First seen in the last 24h. */
  is_new?: boolean;
  computed_at: string;
}

/** How much a stock is being covered, as a life cycle. */
export type Stage = "emerging" | "building" | "crowded" | "steady" | "fading" | "quiet";

/** What that coverage says. */
export type Tone = "positive" | "mixed" | "negative";

export interface SignalTransition {
  /** ISO date the stock entered this stage. */
  date: string;
  stage: Stage;
}

export type SymbolStatus = "ok" | "unknown" | "mismatch";

export type Confidence = "low" | "medium" | "high";

export type StoryKind = "event" | "commentary";

/** What the stock did after a story broke, from the last close before its first
 *  mention. Percentages; `since_excess_pct` is net of SPY over the same dates. */
export interface StoryPriceReaction {
  base_date: string;
  as_of: string;
  trading_days: number;
  day1_pct: number | null;
  since_pct: number | null;
  since_excess_pct: number | null;
}

export interface StoryMember {
  mentioned_at: string;
  sentiment: number | null;
  context: string | null;
  title: string | null;
  channel: string;
  type: string | null;
  url: string | null;
}

/** One underlying development about a stock and its coverage across outlets. */
export interface Story {
  id: string;
  ticker: string;
  company_name?: string | null;
  headline: string;
  kind: StoryKind | null;
  first_seen: string;
  last_seen: string;
  mention_count: number;
  source_count: number;
  channel_count: number;
  channels: string[];
  /** When the third distinct outlet picked it up, if that happened within 72h. */
  spread_at: string | null;
  hours_to_spread: number | null;
  mentions_24h: number;
  avg_sentiment: number;
  first_source: { title: string | null; channel: string; type: string | null; url: string | null };
  price: StoryPriceReaction | null;
  members: StoryMember[];
}

export interface StockStories {
  ticker: string;
  window_days: number;
  mention_count: number;
  assigned_count: number;
  story_count: number;
  echo_ratio: number | null;
  novelty_7d: number | null;
  stories: Story[];
}

export interface StorySource {
  title: string | null;
  channel: string | null;
  type: string | null;
  url: string | null;
  mentioned_at: string;
}

/** A story in the cross-stock feed. Carries takeaways and sources in place of the
 *  full member list. */
export interface FeedStory extends Omit<Story, "members"> {
  /** 0-100 ranking score. */
  importance: number;
  /** Hours from the first mention until the last new outlet joined; null for one outlet. */
  spread_hours: number | null;
  /** 0-1; null when unmeasured. */
  novelty: number | null;
  takeaways: string[];
  sources: StorySource[];
}

export interface StoryFeedResponse {
  window_days: number;
  stories: FeedStory[];
}

export interface MarketIndicator {
  label: string;
  value: string;
  change: string;
  direction: -1 | 0 | 1;
  /** Whether up is good news. False for yields, volatility and oil. */
  directional: boolean;
  date: string;
}

export interface SummaryStory {
  ticker: string;
  company_name: string | null;
  headline: string;
  takeaway: string | null;
  channel_count: number;
  excess_pct: number | null;
}

export interface SummaryEvent {
  kind: "economic" | "earnings" | "holiday";
  date: string;
  /** Exact time with its UTC offset, when one is scheduled. */
  at: string | null;
  title: string;
  detail: string | null;
  ticker: string | null;
  major: boolean;
}

export interface DailySummary {
  date: string;
  generated_at: string;
  markets_as_of: string | null;
  overview: string | null;
  macro: string | null;
  indicators: MarketIndicator[];
  stories: SummaryStory[];
  events: SummaryEvent[];
  calendar_available: boolean;
}

export type AlertKind = "story" | "signal" | "label";
export type AlertSeverity = "alert" | "watch";
export type AlertScope = "all" | "watchlist";

export interface AlertItem {
  id: string;
  kind: AlertKind;
  severity: AlertSeverity;
  title: string;
  detail: string | null;
  metrics: Record<string, unknown>;
  ticker: string | null;
  company_name?: string | null;
  in_watchlist: boolean;
  event_at: string;
  created_at: string;
  read: boolean;
  story: Story | null;
}

export interface UnreadCounts {
  unread: number;
  unread_watchlist: number;
}

export interface AlertList extends UnreadCounts {
  items: AlertItem[];
  has_more: boolean;
}

export interface StockSearchResult {
  ticker: string;
  company_name?: string;
  sector?: string;
}

export interface ThemeTrending {
  id: string;
  name: string;
  description?: string;
  score: number;
  mention_count: number;
  mention_count_7d: number;
  mention_count_30d: number;
  mention_growth_rate: number;
  avg_sentiment: number;
  unique_sources: number;
  confidence?: Confidence;
  ai_summary?: string;
  label?: string;
  previous_label?: string;
  stage?: Stage | null;
  /** The stage a week ago. */
  previous_stage?: Stage | null;
  /** Null when there is too little recent coverage to say. */
  tone?: Tone | null;
  computed_at: string;
}

export interface DashboardStats {
  total_sources: number;
  sources_processing: number;
  total_stocks_tracked: number;
  total_themes_tracked: number;
  top_stock?: string;
  top_theme?: string;
}

export interface StockProfile {
  ticker: string;
  company_name?: string;
  sector?: string;
  symbol_status?: SymbolStatus | null;
  description?: string;
  price: { open?: number; current?: number; currency?: string };
  fundamentals: {
    market_cap?: number;
    pe_ratio?: number;
    price_to_book?: number;
    price_to_sales?: number;
    rsi_14?: number | null;
  };
  momentum_score?: number;
  mention_breakdown: {
    filing: { mention_count: number; avg_sentiment: number; unique_sources: number };
    media: { mention_count: number; avg_sentiment: number; unique_sources: number };
  };
  self_vs_external_breakdown: {
    self: { mention_count: number; avg_sentiment: number; unique_sources: number };
    external: { mention_count: number; avg_sentiment: number; unique_sources: number };
  };
  narrative_summary?: string;
  calls: StockCallSummary;
  signals: StockSignals;
  insiders: InsiderSummary;
}

export interface InsiderTransaction {
  owner_name: string;
  owner_role?: string | null;
  transaction_date: string;
  filed_at: string;
  is_purchase: boolean;
  shares: number;
  price?: number | null;
  value?: number | null;
  shares_owned_after?: number | null;
  is_10b5_1: boolean;
  filing_url?: string | null;
}

export interface RecentInsiderTrade {
  ticker: string;
  company_name?: string | null;
  owner_name: string;
  owner_role?: string | null;
  transaction_date: string;
  filed_at: string;
  is_purchase: boolean;
  shares: number;
  price?: number | null;
  value: number;
  is_10b5_1: boolean;
  filing_url?: string | null;
  /** How many Form 4 lines were collapsed into this one insider decision. */
  lines: number;
}

export interface RecentInsiderTrades {
  window_days: number;
  include_institutions: boolean;
  buys: RecentInsiderTrade[];
  sells: RecentInsiderTrade[];
}

export interface InsiderClusterBuy {
  ticker: string;
  company_name?: string | null;
  buyers: number;
  value: number;
  latest: string;
}

export interface InsiderOverview {
  window_days: number;
  include_institutions: boolean;
  buys: number;
  sells: number;
  buy_value: number;
  sell_value: number;
  net_ratio: number | null;
  stocks: number;
  insiders: number;
  cluster_buys: InsiderClusterBuy[];
}

export interface InsiderSummary {
  window_days: number;
  buys: number;
  sells: number;
  buy_value: number;
  sell_value: number;
  plan_sell_value: number;
  net_value: number;
  net_ratio: number | null;
  discretionary_net_ratio: number | null;
  distinct_buyers: number;
  distinct_sellers: number;
  cluster_buy: boolean;
  cluster_buyers: number;
  latest: InsiderTransaction[];
}

export interface StockSignal {
  key: "management_vs_media" | "narrative_vs_price" | "crowding" | "insiders_vs_narrative";
  severity: "info" | "watch" | "alert";
  title: string;
  detail: string;
  metrics: Record<string, number | string | null>;
}

export interface StockSignals {
  signals: StockSignal[];
  inputs: {
    guidance_direction: string | null;
    sentiment_7d: number | null;
    mentions_7d: number;
    sentiment_prior_23d: number | null;
    mentions_prior_23d: number;
    price_return_20d_pct: number | null;
    attention_percentile: number | null;
    novelty_7d: number | null;
  };
}

export interface ResearchStatus {
  snapshots: number;
  snapshot_from: string | null;
  snapshot_to: string | null;
  price_rows: number;
  price_stocks: number;
  price_from: string | null;
  price_to: string | null;
  benchmark_available: boolean;
  horizons: number[];
}

export interface BacktestBucket {
  bucket: number;
  n: number;
  score_min: number;
  score_max: number;
  mean_return_pct: number;
  mean_excess_pct: number | null;
  median_excess_pct: number | null;
  hit_rate: number | null;
}

export interface FactorIC {
  factor:
    | "score"
    | "avg_sentiment"
    | "mention_count_7d"
    | "share_of_voice"
    | "insider_net_90d"
    | "score_decay"
    | "sentiment_shift";
  ic: number | null;
  n: number;
  mean_daily_ic: number | null;
  t_stat: number | null;
  n_dates: number;
}

export interface BacktestResult {
  horizon: number;
  min_mentions_7d: number;
  n_observations: number;
  n_dates: number;
  date_from: string | null;
  date_to: string | null;
  benchmark: string;
  benchmark_available: boolean;
  buckets: BacktestBucket[];
  spread_excess_pct: number | null;
  factor_ic: FactorIC[];
}

export interface SourceReliability {
  channel_key: string;
  source_type: string | null;
  horizon: number;
  n_calls: number;
  n_scored: number;
  hits: number;
  hit_rate: number | null;
  wilson_lower: number | null;
  mean_alpha_pct: number | null;
  weight: number;
  computed_at: string;
}

export type CallType = "buy" | "sell" | "hold" | "avoid" | "watch";

export interface StockCall {
  call: CallType;
  price_target?: number | null;
  reasoning?: string | null;
  called_at: string;
  source_title?: string | null;
  source_type: string;
  source_channel?: string | null;
  source_url?: string | null;
}

export interface StockCallSummary {
  window_days: number;
  total: number;
  counts: Record<CallType, number>;
  consensus?: number | null;
  latest: StockCall[];
}

export interface ThemeImpactEntry {
  target: string;
  target_type: "theme" | "market" | "stock";
  direction: "up" | "down";
  label: "Positive correlation" | "Negative correlation" | "Neutral" | "Historically correlated" | "Currently diverging";
  rationale: string;
}

export interface ThemeImpactAnalysis {
  rising: ThemeImpactEntry[];
  falling: ThemeImpactEntry[];
}

export interface ThemeProfile {
  name: string;
  description?: string;
  momentum_score?: number;
  mention_breakdown: {
    filing: { mention_count: number; avg_sentiment: number; unique_sources: number };
    media: { mention_count: number; avg_sentiment: number; unique_sources: number };
  };
  top_stocks: { ticker: string; company_name?: string; co_mentions: number }[];
  impact_analysis?: ThemeImpactAnalysis;
}

export interface ThemeIndexPoint {
  date: string;
  value: number;
  constituents: number;
}

export interface ThemeWeek {
  week: string;
  index_value: number | null;
  index_return_pct: number | null;
  mention_count: number;
  avg_sentiment: number | null;
}

export interface LeadLag {
  leads: number | null;
  coincident: number | null;
  lags: number | null;
  n_weeks: number;
  verdict: "leads" | "coincident" | "lags" | "none" | null;
}

export interface ThemeIndex {
  theme: string;
  window_days: number;
  constituents: { ticker: string; company_name?: string | null; co_mentions: number; has_prices: boolean }[];
  index: ThemeIndexPoint[];
  weekly: ThemeWeek[];
  lead_lag: { avg_sentiment: LeadLag; mention_count: LeadLag };
  index_return_pct: number | null;
}

export interface BasketBreakdown {
  mention_count: number;
  avg_sentiment: number;
  unique_sources: number;
  /** Same-length window immediately before the one shown. Both this and
   *  mention_delta are 0 for range="all", which has no prior period. */
  prior_mention_count: number;
  mention_delta: number;
}

/** Trailing window the watchlist counts are measured over. */
export type WatchlistRange = "7d" | "30d" | "all";

export interface WatchlistItem {
  ticker: string;
  company_name?: string;
  momentum_score?: number;
  added_at: string;
  baskets: {
    youtube: BasketBreakdown;
    news: BasketBreakdown;
    filing: BasketBreakdown;
  };
  /** Narrative stage and market context, mirroring StockTrending so the
   *  watchlist can show the same columns the browse page does. */
  label?: string;
  previous_label?: string;
  stage?: Stage | null;
  /** The stage a week ago. */
  previous_stage?: Stage | null;
  /** Null when there is too little recent coverage to say. */
  tone?: Tone | null;
  current_price?: number;
  market_cap?: number;
  rsi_14?: number | null;
  day_change_pct?: number | null;
  mention_spark_7d?: number[] | null;
  symbol_status?: SymbolStatus | null;
  mention_count_7d?: number;
  mention_count_30d?: number;
  avg_sentiment?: number;
  unique_sources?: number;
}

export interface PodcastFeed {
  id: string;
  url: string;
  label: string;
  source_type: string;
  last_polled_at?: string;
  created_at: string;
  episode_count: number;
  latest_episode_at?: string;
}

export interface PodcastEpisode {
  id: string;
  title?: string;
  published_at?: string;
  status: "pending" | "processing" | "completed" | "failed";
  duration_seconds?: number;
  error_message?: string;
  summary?: string;
}

export interface ScoredCall {
  ticker: string;
  call: CallType;
  price_target?: number | null;
  reasoning?: string | null;
  called_at: string;
  source_id: string;
  source_title?: string | null;
  source_url?: string | null;
  /** False for hold/watch, which take no side and so can't be right or wrong. */
  directional: boolean;
  return_pct?: number | null;
  benchmark_return_pct?: number | null;
  excess_return_pct?: number | null;
  /** Excess return signed by the call's direction; positive means the call was right. */
  alpha_pct?: number | null;
  /** Null while the call is directional but too recent to have a realized return. */
  correct?: boolean | null;
  /** Open-ended return from the call to the latest close we hold. Never scored. */
  return_since_pct?: number | null;
  /** The date return_since_pct runs to — the last close, which may lag today. */
  since_as_of?: string | null;
  since_trading_days?: number | null;
}

export interface ChannelTrackRecord {
  channel_key: string;
  source_type: string | null;
  horizon: number;
  benchmark: string | null;
  n_calls: number;
  n_scored: number;
  hits: number;
  hit_rate: number | null;
  wilson_lower: number | null;
  mean_alpha_pct: number | null;
  weight: number;
  calls: ScoredCall[];
}

export interface PodcastFeedDetail extends PodcastFeed {
  episodes: PodcastEpisode[];
}

export interface PodcastSearchResult {
  title: string;
  publisher?: string;
  artwork_url?: string;
  feed_url: string;
}

export interface YoutubeChannelResolution {
  channel_id: string;
  title: string;
  feed_url: string;
}

export interface StarterFeed {
  label: string;
  url: string;
  source_type: string;
}

export interface OnboardingOptions {
  sectors: { name: string; tickers: string[]; feeds: StarterFeed[] }[];
  general_feeds: StarterFeed[];
}

export interface OnboardingBackfill {
  status: "running" | "completed" | "skipped";
  job_id?: string | null;
  detail?: string | null;
  steps_total: number;
  steps_done: number;
  current_step?: string | null;
  sources_created: number;
  failed_steps: string[];
}

export interface OnboardingResult {
  sectors: string[];
  tickers_added: string[];
  tickers_existing: string[];
  tickers_unresolved: string[];
  feeds_added: string[];
  feeds_existing: string[];
  backfill: OnboardingBackfill;
}

export interface RedditFeed {
  id: string;
  subreddit: string;
  last_polled_at?: string;
  created_at: string;
  post_count: number;
}

export interface RedditPost {
  id: string;
  title?: string | null;
  url?: string | null;
  published_at?: string | null;
  created_at?: string | null;
  status: string;
  error_message?: string | null;
  summary?: string | null;
}

export interface RedditTopTicker {
  ticker: string;
  company_name?: string | null;
  symbol_status?: SymbolStatus | null;
  mention_count: number;
  unique_posts: number;
  avg_sentiment?: number | null;
}

export interface RedditFeedDetail extends RedditFeed {
  posts: RedditPost[];
  top_tickers: RedditTopTicker[];
}

export interface RedditOverview {
  feeds: RedditFeed[];
  total_posts: number;
  top_tickers_7d: RedditTopTicker[];
  trailing_days: number;
  /** Scheduled polling is paused; feeds stay subscribed. */
  paused: boolean;
}

export type XFeedKind = "account" | "search";

export interface XFeed {
  id: string;
  kind: XFeedKind;
  value: string;
  label: string;
  last_polled_at?: string;
  created_at: string;
  post_count: number;
}

/** One ingested X post — each post is its own source. */
export interface XPost {
  id: string;
  title?: string | null;
  url?: string | null;
  published_at?: string | null;
  created_at?: string | null;
  status: string;
  error_message?: string | null;
  summary?: string | null;
  handle?: string | null;
  like_count?: number | null;
  repost_count?: number | null;
}

export interface XTopTicker {
  ticker: string;
  company_name?: string | null;
  symbol_status?: SymbolStatus | null;
  mention_count: number;
  unique_posts: number;
  avg_sentiment?: number | null;
}

export interface XFeedDetail extends XFeed {
  posts: XPost[];
  top_tickers: XTopTicker[];
}

export interface XOverview {
  feeds: XFeed[];
  total_posts: number;
  top_tickers_7d: XTopTicker[];
  trailing_days: number;
  /** False when no bearer token is set — the page shows setup steps instead. */
  configured: boolean;
  /** Scheduled polling is paused; feeds stay subscribed. */
  paused: boolean;
}

export interface XStatus {
  configured: boolean;
  ok: boolean;
  detail: string;
  rate_limited: boolean;
  reset_at?: number | null;
}

export interface XDigestTicker {
  ticker: string;
  mention_count: number;
}

/** One trading day's AI recap of the tracked X feeds. */
export interface XDigest {
  digest_date: string;
  summary?: string | null;
  post_count: number;
  mention_count: number;
  top_tickers: XDigestTicker[];
  generated_at?: string | null;
  /** False when the day has no recap yet (not generated, or no posts that day). */
  available: boolean;
}

export interface XDigestDay {
  digest_date: string;
  has_digest: boolean;
  post_count: number;
}

export interface StockFiling {
  id: string;
  type: string;
  url?: string;
  title?: string;
  published_at?: string;
  period?: string;
  teaser?: string;
  summary?: string;
  filing_summary?: string;
  revenue?: number;
  revenue_yoy_pct?: number;
  revenue_qoq_pct?: number;
  eps?: number;
  eps_yoy_pct?: number;
  eps_qoq_pct?: number;
  net_income?: number;
  guidance_direction?: "raised" | "lowered" | "maintained" | "initiated";
  capital_returns?: string;
  strategic_actions?: string;
}

/** A 10-Q/10-K on the cross-company Filings page. */
export interface FilingFeedItem extends StockFiling {
  ticker?: string | null;
  company?: string | null;
}

export type PeriodicForm = "10-Q" | "10-K";

export interface FilingFeed {
  filings: FilingFeedItem[];
  /** Matching filings for the selected form (both forms when none selected). */
  total: number;
  /** Matching filings per form, ignoring the form filter, for the tab labels. */
  counts: Record<PeriodicForm, number>;
}

export interface Mention {
  source_title?: string;
  source_type?: string;
  source_channel?: string;
  source_url?: string;
  sentiment_score: number;
  context: string;
  mentioned_at: string;
}
