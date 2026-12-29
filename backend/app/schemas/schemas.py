from pydantic import BaseModel, Field, HttpUrl, computed_field, field_validator
from typing import Optional, List
from datetime import datetime, date
from uuid import UUID


# --- Ingest ---

class YouTubeIngestRequest(BaseModel):
    url: str
    source_type: str = "youtube"

    @field_validator("url")
    @classmethod
    def validate_youtube_url(cls, v: str) -> str:
        if not any(domain in v for domain in ["youtube.com", "youtu.be"]):
            raise ValueError("URL must be a YouTube link")
        return v


class TranscriptUploadRequest(BaseModel):
    title: str
    content: str
    source_type: str = "upload"
    channel: Optional[str] = None
    published_at: Optional[datetime] = None


# --- Sources ---

class SourceResponse(BaseModel):
    id: UUID
    type: str
    url: Optional[str]
    title: Optional[str]
    channel: Optional[str]
    published_at: Optional[datetime]
    duration_seconds: Optional[int]
    status: str
    error_message: Optional[str]
    source_metadata: Optional[dict] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SourceListResponse(BaseModel):
    sources: List[SourceResponse]
    total: int


# --- Stocks ---

class StockMomentumResponse(BaseModel):
    id: UUID
    ticker: str
    company_name: Optional[str]
    sector: Optional[str]
    is_public: Optional[bool] = None
    # "ok" | "unknown" | "mismatch" | None (never checked) -- see services/symbols.py.
    # Anything but "ok"/None names something with no tradeable US symbol behind it.
    symbol_status: Optional[str] = None
    score: float
    mention_count: int
    mention_count_7d: int
    mention_count_30d: int
    mention_growth_rate: float
    avg_sentiment: float
    unique_sources: int
    ai_summary: Optional[str]
    label: Optional[str] = None
    previous_label: Optional[str] = None
    # Coverage life cycle now and a week ago, and what the coverage says; see
    # services/stages.py. `label` is the older sentiment-only reading.
    stage: Optional[str] = None
    previous_stage: Optional[str] = None
    tone: Optional[str] = None
    current_price: Optional[float] = None
    market_cap: Optional[float] = None
    novelty_7d: Optional[float] = None
    # Wilder's 14-period RSI on daily closes, 0-100. None when the stock has too
    # little price history (or no tradeable symbol) to compute one.
    rsi_14: Optional[float] = None
    # Percent change between the last two stored daily closes. None when fewer
    # than two closes exist. This is last-completed-session, not intraday.
    day_change_pct: Optional[float] = None
    # Daily mention counts over the trailing 7 days, oldest first, zero-filled.
    # None when the stock had no mentions in the window.
    mention_spark_7d: Optional[List[int]] = None
    # --- narrative fields for the stocks list ---
    # Top themes co-mentioned with this stock, most-co-mentioned first.
    themes: List[str] = []
    # One sentence on why the stock is being talked about. Prefers the generated
    # ai_summary; falls back to a real extracted mention. None when neither
    # exists, in which case the UI hides the element rather than showing filler.
    summary: Optional[str] = None
    # Mentions split into the three buckets the source-mix bar shows.
    source_mix: Optional[dict] = None
    # True when the stock was first seen in the last 24h.
    is_new: bool = False
    computed_at: datetime

    @computed_field
    @property
    def confidence(self) -> str:
        from app.services.momentum import confidence_label

        return confidence_label(self.mention_count, self.unique_sources)

    class Config:
        from_attributes = True


class StockListResponse(BaseModel):
    stocks: List[StockMomentumResponse]
    total: int


class StockFilingResponse(BaseModel):
    id: UUID
    type: str
    url: Optional[str]
    title: Optional[str]
    published_at: Optional[datetime]
    period: Optional[str] = None
    teaser: Optional[str] = None
    summary: Optional[str] = None
    filing_summary: Optional[str] = None
    revenue: Optional[float] = None
    revenue_yoy_pct: Optional[float] = None
    revenue_qoq_pct: Optional[float] = None
    eps: Optional[float] = None
    eps_yoy_pct: Optional[float] = None
    eps_qoq_pct: Optional[float] = None
    net_income: Optional[float] = None
    guidance_direction: Optional[str] = None
    capital_returns: Optional[str] = None
    strategic_actions: Optional[str] = None

    @classmethod
    def from_source(cls, source, **extra):
        """Build from a filing Source; the extracted fields live in its metadata."""
        meta = source.source_metadata or {}
        fields = {
            name: meta.get(name)
            for name in cls.model_fields
            if name not in ("id", "type", "url", "title", "published_at") and name not in extra
        }
        return cls(
            id=source.id,
            type=source.type,
            url=source.url,
            title=source.title,
            published_at=source.published_at,
            **fields,
            **extra,
        )


class StockFilingListResponse(BaseModel):
    filings: List[StockFilingResponse]


class FilingFeedItem(StockFilingResponse):
    """A filing on the cross-company Filings page, so it carries whose it is."""
    ticker: Optional[str] = None
    company: Optional[str] = None


class FilingFeedResponse(BaseModel):
    filings: List[FilingFeedItem]
    total: int
    counts: dict[str, int]


# --- Themes ---

class ThemeMomentumResponse(BaseModel):
    id: UUID
    name: str
    description: Optional[str]
    score: float
    mention_count: int
    mention_count_7d: int
    mention_count_30d: int
    mention_growth_rate: float
    avg_sentiment: float
    unique_sources: int
    ai_summary: Optional[str]
    label: Optional[str] = None
    previous_label: Optional[str] = None
    # Coverage life cycle now and a week ago, and what the coverage says; see
    # services/stages.py. `label` is the older sentiment-only reading.
    stage: Optional[str] = None
    previous_stage: Optional[str] = None
    tone: Optional[str] = None
    computed_at: datetime

    @computed_field
    @property
    def confidence(self) -> str:
        from app.services.momentum import confidence_label

        return confidence_label(self.mention_count, self.unique_sources)

    class Config:
        from_attributes = True


class ThemeListResponse(BaseModel):
    themes: List[ThemeMomentumResponse]
    total: int


class ThemeTrackRequest(BaseModel):
    name: str


# --- Watchlist ---

class WatchlistAddRequest(BaseModel):
    ticker: str


class BasketBreakdown(BaseModel):
    mention_count: int
    avg_sentiment: float
    unique_sources: int
    # Same-length window immediately before the one being shown, and the change
    # between them. Both are 0 when range="all", which has no prior period.
    prior_mention_count: int = 0
    mention_delta: int = 0


class WatchlistItemResponse(BaseModel):
    ticker: str
    company_name: Optional[str]
    momentum_score: Optional[float]
    added_at: datetime
    baskets: dict[str, BasketBreakdown]
    # Narrative stage and market context, mirroring StockMomentumResponse so the
    # watchlist shows no less than the browse page does for the same ticker.
    label: Optional[str] = None
    previous_label: Optional[str] = None
    # Coverage life cycle now and a week ago, and what the coverage says; see
    # services/stages.py. `label` is the older sentiment-only reading.
    stage: Optional[str] = None
    previous_stage: Optional[str] = None
    tone: Optional[str] = None
    current_price: Optional[float] = None
    market_cap: Optional[float] = None
    rsi_14: Optional[float] = None
    day_change_pct: Optional[float] = None
    mention_spark_7d: Optional[List[int]] = None
    symbol_status: Optional[str] = None
    mention_count_7d: Optional[int] = None
    mention_count_30d: Optional[int] = None
    avg_sentiment: Optional[float] = None
    unique_sources: Optional[int] = None


class WatchlistListResponse(BaseModel):
    items: List[WatchlistItemResponse]
    range: str = "7d"


# --- Podcast Feeds ---

class PodcastFeedAddRequest(BaseModel):
    url: str
    label: str
    source_type: str = "news"


class PodcastFeedResponse(BaseModel):
    id: UUID
    url: str
    label: str
    source_type: str
    last_polled_at: Optional[datetime]
    created_at: datetime
    episode_count: int = 0
    latest_episode_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class PodcastFeedListResponse(BaseModel):
    feeds: List[PodcastFeedResponse]


class PodcastEpisodeResponse(BaseModel):
    id: UUID
    title: Optional[str]
    published_at: Optional[datetime]
    status: str
    duration_seconds: Optional[int]
    error_message: Optional[str]
    summary: Optional[str] = None


class PodcastFeedDetailResponse(PodcastFeedResponse):
    episodes: List[PodcastEpisodeResponse]


# --- Onboarding ---

class StarterFeedResponse(BaseModel):
    label: str
    url: str
    source_type: str


class StarterSectorResponse(BaseModel):
    name: str
    tickers: List[str]
    feeds: List[StarterFeedResponse]


class OnboardingOptionsResponse(BaseModel):
    sectors: List[StarterSectorResponse]
    general_feeds: List[StarterFeedResponse]


class OnboardingRequest(BaseModel):
    # Capped because each new ticker and show adds filings and episodes to the
    # backfill, which is paid for in OpenAI calls.
    sectors: List[str] = Field(default_factory=list, max_length=5)
    tickers: List[str] = Field(default_factory=list, max_length=20)


class OnboardingBackfillResponse(BaseModel):
    status: str  # running | completed | skipped
    job_id: Optional[str] = None
    detail: Optional[str] = None
    steps_total: int = 0
    steps_done: int = 0
    current_step: Optional[str] = None
    sources_created: int = 0
    failed_steps: List[str] = []


class OnboardingResponse(BaseModel):
    sectors: List[str]
    tickers_added: List[str]
    tickers_existing: List[str]
    tickers_unresolved: List[str]
    feeds_added: List[str]
    feeds_existing: List[str]
    backfill: OnboardingBackfillResponse


# --- Reddit Feeds ---

class RedditFeedAddRequest(BaseModel):
    subreddit: str


class RedditFeedResponse(BaseModel):
    id: UUID
    subreddit: str
    last_polled_at: Optional[datetime]
    created_at: datetime
    post_count: int = 0

    class Config:
        from_attributes = True


class RedditFeedListResponse(BaseModel):
    feeds: List[RedditFeedResponse]


class RedditPostResponse(BaseModel):
    """One ingested post on a subreddit's landing page. The AI summary rides along
    so the list can say what each post was about without a fetch per row."""
    id: UUID
    title: Optional[str]
    url: Optional[str]
    published_at: Optional[datetime]
    created_at: Optional[datetime]
    status: str
    error_message: Optional[str]
    summary: Optional[str] = None


class RedditTopTicker(BaseModel):
    """A ticker ranked by how often a subreddit's posts mentioned it."""
    ticker: str
    company_name: Optional[str] = None
    symbol_status: Optional[str] = None
    mention_count: int
    unique_posts: int
    avg_sentiment: Optional[float] = None


class RedditFeedDetailResponse(RedditFeedResponse):
    posts: List[RedditPostResponse]
    top_tickers: List[RedditTopTicker]


class RedditOverviewResponse(BaseModel):
    """The multi-feed Reddit landing page: every subscribed subreddit plus what
    Reddit as a whole has been talking about lately."""
    feeds: List[RedditFeedResponse]
    total_posts: int
    top_tickers_7d: List[RedditTopTicker]
    trailing_days: int
    paused: bool = False


class IngestionPauseRequest(BaseModel):
    paused: bool


class IngestionPauseResponse(BaseModel):
    platform: str
    paused: bool


# --- X (Twitter) ---

class XFeedAddRequest(BaseModel):
    """Either an account handle or a raw X search query. `kind` defaults to account
    since tracking a specific voice is the common case."""
    kind: str = "account"
    value: str
    label: Optional[str] = None


class XFeedResponse(BaseModel):
    id: UUID
    kind: str
    value: str
    label: str
    last_polled_at: Optional[datetime]
    created_at: datetime
    post_count: int = 0

    class Config:
        from_attributes = True


class XFeedListResponse(BaseModel):
    feeds: List[XFeedResponse]
    configured: bool


class XPostResponse(BaseModel):
    """One ingested X post. Each post is its own Source, so a feed's mention counts
    are counts of real posts (see tasks/x_poll.py)."""
    id: UUID
    title: Optional[str]
    url: Optional[str]
    published_at: Optional[datetime]
    created_at: Optional[datetime]
    status: str
    error_message: Optional[str]
    summary: Optional[str] = None
    handle: Optional[str] = None
    like_count: Optional[int] = None
    repost_count: Optional[int] = None


class XTopTicker(BaseModel):
    """A ticker ranked by how often an X feed's posts mentioned it."""
    ticker: str
    company_name: Optional[str] = None
    symbol_status: Optional[str] = None
    mention_count: int
    unique_posts: int
    avg_sentiment: Optional[float] = None


class XFeedDetailResponse(XFeedResponse):
    posts: List[XPostResponse]
    top_tickers: List[XTopTicker]


class XOverviewResponse(BaseModel):
    """The X landing page: every tracked feed plus what X has been talking about
    lately. `configured` is false when no bearer token is set, which the page uses
    to show setup instructions instead of an empty state."""
    feeds: List[XFeedResponse]
    total_posts: int
    top_tickers_7d: List[XTopTicker]
    trailing_days: int
    configured: bool
    paused: bool = False


class XDigestTicker(BaseModel):
    ticker: str
    mention_count: int


class XDigestResponse(BaseModel):
    """One trading day's AI recap of the tracked X feeds."""
    digest_date: date
    summary: Optional[str] = None
    post_count: int = 0
    mention_count: int = 0
    top_tickers: List[XDigestTicker] = []
    generated_at: Optional[datetime] = None
    # False when the requested day has no recap yet (not generated, or no posts).
    available: bool = True


class XDigestDay(BaseModel):
    """One entry in the day picker."""
    digest_date: date
    has_digest: bool
    post_count: int


class XDigestListResponse(BaseModel):
    days: List[XDigestDay]


class XStatusResponse(BaseModel):
    configured: bool
    ok: bool
    detail: str
    rate_limited: bool = False
    reset_at: Optional[int] = None


# --- Dashboard Stats ---

class DashboardStats(BaseModel):
    total_sources: int
    sources_processing: int
    total_stocks_tracked: int
    total_themes_tracked: int
    top_stock: Optional[str]
    top_theme: Optional[str]


# --- Processing result (internal) ---

class ExtractionResult(BaseModel):
    stocks: List[dict]
    themes: List[dict]
    summary: str
