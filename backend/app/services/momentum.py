import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy import select, func, and_, or_, distinct, case, desc, null
from app.models.models import (
    Stock, Theme, StockMention, ThemeMention,
    StockMomentum, ThemeMomentum, Source,
)

logger = logging.getLogger(__name__)

# Press releases & earnings transcripts vs. general media coverage (CNBC, Bloomberg,
# YouTube, podcasts, pasted transcripts). Everything not explicitly a filing/earnings
# type is treated as media.
FILING_SOURCE_TYPES = ("10-K", "10-Q", "8-K", "earnings_call")

# Watchlist media baskets — finer-grained than the filing/media split above, used to
# show where a watched ticker's narrative is actually coming from. Source.type values
# are tagged at ingestion time (YouTube tab -> "youtube", Paste Transcript tab lets the
# user pick "news" or "reddit", SEC Filings tab -> 10-K/10-Q/8-K). Reddit types are
# still recognised here but excluded from every metric; see EXCLUDED_SOURCE_TYPES.
YOUTUBE_SOURCE_TYPES = ("youtube",)
PODCAST_SOURCE_TYPES = ("podcast",)
NEWS_SOURCE_TYPES = ("news", "cnbc", "bloomberg")
REDDIT_SOURCE_TYPES = ("reddit", "wallstreetbets", "r/wallstreetbets", "r/stocks")
TWITTER_SOURCE_TYPES = ("twitter", "x")

# Channels that are still ingested (the pollers, feeds and /api/reddit endpoints keep
# working) but are kept out of every metric and every mention-derived view: momentum
# score and label, trending lists, breakdowns, watchlist baskets, source mix,
# sparklines, signals and snapshots. Reddit was pulled from the product on
# 2026-12-02; delete it from this set to bring it back.
EXCLUDED_SOURCE_TYPES: frozenset[str] = frozenset(t.lower() for t in REDDIT_SOURCE_TYPES)


# Individual outlets (Source.channel, lowercase) kept out of the same metrics and
# views. Their sources, transcripts and mentions stay in the database and on the
# Sources page. The Motley Fool was dropped on 2026-12-28; delete it from this set and
# refresh momentum to bring it back.
EXCLUDED_CHANNELS: frozenset[str] = frozenset({"the motley fool"})


def is_excluded_source_type(source_type: Optional[str]) -> bool:
    """True when a Source.type is ingested but must not count toward anything shown."""
    return bool(source_type) and source_type.lower() in EXCLUDED_SOURCE_TYPES


def is_excluded_source(source_type: Optional[str], channel: Optional[str]) -> bool:
    """Python twin of scored_source_filter: True when a source must not count."""
    return is_excluded_source_type(source_type) or (channel or "").strip().lower() in EXCLUDED_CHANNELS


def listed_source_filter():
    """SQL filter for the Sources page: hides excluded types, but still lists
    excluded channels, whose data is kept and can be browsed."""
    return func.lower(func.coalesce(Source.type, "")).notin_(EXCLUDED_SOURCE_TYPES)


def scored_source_filter():
    """SQL filter keeping only sources that count toward metrics. Matches
    case-insensitively and keeps untyped and unnamed sources. Every query using it
    must join Source."""
    return and_(
        listed_source_filter(),
        func.lower(func.trim(func.coalesce(Source.channel, ""))).notin_(EXCLUDED_CHANNELS),
    )


# Types whose Source.channel is one show or outlet speaking with one voice. A subreddit
# or a run of filings isn't: there, several mentions in a day are separate voices.
SHOW_SOURCE_TYPES = YOUTUBE_SOURCE_TYPES + PODCAST_SOURCE_TYPES + NEWS_SOURCE_TYPES


def _show_day(mentioned_at):
    """The US calendar day of a UTC timestamp, so an evening episode stays on its own day."""
    return func.date(func.timezone("America/New_York", func.timezone("UTC", mentioned_at)))


def repeat_mention_ids(mention_model):
    """Ids of mentions that repeat what the same show already said about the same stock
    (or theme) that day. The day's first mention isn't one of them, so a later episode
    never changes what has already been counted."""
    mention, source = aliased(mention_model), aliased(Source)
    parent = mention.stock_id if hasattr(mention_model, "stock_id") else mention.theme_id
    show = func.lower(func.trim(source.channel))
    ranked = (
        select(
            mention.id.label("id"),
            func.row_number()
            .over(
                partition_by=(parent, show, _show_day(mention.mentioned_at)),
                order_by=(mention.mentioned_at, mention.id),
            )
            .label("nth"),
        )
        .join(source, mention.source_id == source.id)
        .where(func.lower(source.type).in_(SHOW_SOURCE_TYPES), show != "", mention.mentioned_at.isnot(None))
        .subquery()
    )
    return select(ranked.c.id).where(ranked.c.nth > 1)


def counted_mention_filter(mention_model):
    """SQL filter for every number built from mentions: scored sources only, and each
    show at most once per stock (or theme) per day. Bloomberg Stock Movers posts about
    eight episodes a day, and five of them on one stock are one show repeating itself.

    Lists of mentions and stories don't use this: they show every episode. Like
    scored_source_filter, needs a join to Source."""
    return and_(scored_source_filter(), mention_model.id.notin_(repeat_mention_ids(mention_model)))


WATCHLIST_BASKETS = {
    "youtube": YOUTUBE_SOURCE_TYPES,
    "news": NEWS_SOURCE_TYPES,
    "filing": FILING_SOURCE_TYPES,
}

# Mapping used by the /trending?channel= filter on the dashboard media breakout.
MEDIA_CHANNEL_SOURCE_TYPES: dict[str, tuple[str, ...]] = {
    "youtube": YOUTUBE_SOURCE_TYPES,
    "podcast": PODCAST_SOURCE_TYPES,
    "news": NEWS_SOURCE_TYPES,
    "x": TWITTER_SOURCE_TYPES,
}

# A company talking about itself in its own press release isn't an independent signal
# the way outside coverage is, so self-mentions count for less toward momentum scoring
# (frequency/growth/sentiment) -- though raw mention counts shown in the UI stay
# unweighted so users see real totals, not a discounted number.
SELF_MENTION_WEIGHT = 0.3

# Reddit is the noisiest channel we ingest: anonymous, high-volume, and prone to
# coordinated enthusiasm, so a bullish thread is weaker evidence about a stock than
# a bullish segment on CNBC or a line in an earnings call. Its mentions therefore
# count for less toward the blended momentum score (frequency/growth/sentiment).
# This is a flat prior on the channel, independent of the per-source track record in
# Source.reliability_weight, which the two multiply with. Raw mention counts and the
# per-channel Reddit sentiment shown in the watchlist breakdown stay unweighted --
# a Reddit row should report what Reddit actually said.
REDDIT_SENTIMENT_WEIGHT = 0.4

# Flat per-channel prior on how much a mention counts toward blended scoring.
# Channels not listed here are full weight.
SOURCE_TYPE_WEIGHTS: dict[str, float] = {t: REDDIT_SENTIMENT_WEIGHT for t in REDDIT_SOURCE_TYPES}


def source_type_weight(source_type: Optional[str]) -> float:
    """Flat scoring weight for a source channel (1.0 when unknown/untyped)."""
    if not source_type:
        return 1.0
    return SOURCE_TYPE_WEIGHTS.get(source_type.lower(), 1.0)


LABEL_ORDER = ("positive", "building", "mixed", "fading", "negative")

# Growth compares the last 7 days against the *preceding* 23 days (days 8-30), so the
# baseline never contains the period being measured.
RECENT_WINDOW_DAYS = 7
PRIOR_WINDOW_DAYS = 23

# Pseudo-counts pull small samples toward "nothing happened" so a single Reddit post
# can't register as a maxed-out growth spike or a decisive sentiment reading.
GROWTH_PSEUDO_COUNT = 2.0
SENTIMENT_PSEUDO_COUNT = 3.0

# Recency decay (research only for now -- a candidate replacement for the hard 30-day
# window). A mention's weight halves every DECAY_HALF_LIFE_DAYS; anything older than
# DECAY_LOOKBACK_DAYS is dropped (its weight would be under 0.3% anyway).
DECAY_HALF_LIFE_DAYS = 7.0
DECAY_LOOKBACK_DAYS = 60


def decay_factor(age_days: float, half_life: float = DECAY_HALF_LIFE_DAYS) -> float:
    """Weight multiplier for a mention `age_days` old: 1.0 now, 0.5 one half-life ago."""
    return 0.5 ** (max(age_days, 0.0) / half_life)


def sentiment_shift(
    sum_7d: float, w_7d: float, sum_prior: float, w_prior: float, pseudo: float = SENTIMENT_PSEUDO_COUNT
) -> Optional[float]:
    """Change in weighted average sentiment, last 7 days vs. the 23 before, shrunk
    toward zero when either side is thin. None when either window is empty -- there
    is nothing to compare, which is different from "no change"."""
    if w_7d <= 0 or w_prior <= 0:
        return None
    diff = sum_7d / w_7d - sum_prior / w_prior
    n_eff = w_7d * w_prior / (w_7d + w_prior)
    return diff * n_eff / (n_eff + pseudo)


def sentiment_to_label(avg_sentiment: float) -> str:
    if avg_sentiment >= 50:
        return "positive"
    elif avg_sentiment >= 20:
        return "building"
    elif avg_sentiment > -20:
        return "mixed"
    elif avg_sentiment > -50:
        return "fading"
    return "negative"


def confidence_label(total_mentions: int, unique_sources: int) -> str:
    """How much to trust the sentiment/score given the sample behind it."""
    if total_mentions < 3 or unique_sources < 2:
        return "low"
    if total_mentions >= 10 and unique_sources >= 3:
        return "high"
    return "medium"


def growth_component(recent_7d: float, prior_23d: float, pseudo: float = GROWTH_PSEUDO_COUNT) -> float:
    """0-1 growth signal from a shrunk log-ratio of recent vs. expected weekly mentions.
    Flat activity -> 0.5; 4x the expected rate saturates at 1.0; a quarter of it floors at 0."""
    expected_7d = prior_23d * RECENT_WINDOW_DAYS / PRIOR_WINDOW_DAYS
    ratio = (recent_7d + pseudo) / (expected_7d + pseudo)
    return min(max(0.5 + math.log2(ratio) / 2, 0.0), 1.0)


def shrunk_sentiment(
    avg_sentiment: float, n: float, market_avg_sentiment: float = 0.0, pseudo: float = SENTIMENT_PSEUDO_COUNT
) -> float:
    """Sentiment relative to the whole universe's average, pulled toward zero when the
    sample is small. +40 when everything is +40 is noise, and +90 from one mention is
    a guess."""
    if n <= 0:
        return 0.0
    return (avg_sentiment - market_avg_sentiment) * n / (n + pseudo)


def share_of_voice_percentile(share: float, all_shares: list[float]) -> float:
    """Mid-rank percentile (0-1) of one entity's share of all mentions. Relative
    attention that doesn't move when we simply ingest more sources in a given week."""
    if not all_shares:
        return 0.0
    below = sum(1 for s in all_shares if s < share)
    ties = sum(1 for s in all_shares if s == share)
    return (below + 0.5 * ties) / len(all_shares)


def _compute_score(
    freq_percentile: float,
    recent_7d: float,
    prior_23d: float,
    avg_sentiment: float,
    total_mentions: float,
    unique_sources: int,
    market_avg_sentiment: float = 0.0,
) -> float:
    """
    Weighted momentum score (0–100).
    - 30% share-of-voice percentile
    - 30% growth (recent 7d vs. prior 23d, shrunk)
    - 25% sentiment (market-relative, shrunk)
    - 15% cross-source diversity
    """
    freq = min(max(freq_percentile, 0.0), 1.0)
    growth = growth_component(recent_7d, prior_23d)
    sentiment_norm = (shrunk_sentiment(avg_sentiment, total_mentions, market_avg_sentiment) + 100) / 200.0
    cross = min(unique_sources / 5.0, 1.0)

    score = (0.30 * freq + 0.30 * growth + 0.25 * sentiment_norm + 0.15 * cross) * 100
    return round(min(max(score, 0), 100), 1)


def _source_type_weight_expr():
    """SQL form of source_type_weight(): the flat per-channel prior, matched
    case-insensitively against Source.type."""
    return case(
        *[
            (func.lower(func.coalesce(Source.type, "")) == t, w)
            for t, w in SOURCE_TYPE_WEIGHTS.items()
        ],
        else_=1.0,
    )


def _mention_weight_expr(mention_model):
    """Per-mention weight: self-mentions discounted, then scaled by the channel's flat
    prior (Reddit counts for less) and by the source's own track record
    (Source.reliability_weight, 1.0 when unknown). Every query using this must join
    Source."""
    reliability = func.coalesce(Source.reliability_weight, 1.0) * _source_type_weight_expr()
    if hasattr(mention_model, "is_self_mention"):
        return case((mention_model.is_self_mention.is_(True), SELF_MENTION_WEIGHT), else_=1.0) * reliability
    # Themes have no "self-mention" concept (no single company files a theme).
    return reliability


@dataclass
class MentionStats:
    total: int = 0
    recent_7d: int = 0
    recent_30d: int = 0
    prior_23d: int = 0
    avg_sentiment: float = 0.0
    unique_sources: int = 0
    w_total: float = 0.0
    w_recent_7d: float = 0.0
    w_recent_30d: float = 0.0
    w_prior_23d: float = 0.0
    w_sentiment_sum: float = 0.0
    # 30-day-window versions of sentiment and source diversity, which the score uses so
    # a stock's long history can't outweigh what is being said about it now.
    w_sentiment_sum_30d: float = 0.0
    unique_sources_30d: int = 0
    # Research-only inputs, filled by the point-in-time snapshot rebuild:
    # 7-day weighted sentiment sum (for sentiment shift) and recency-decayed
    # attention, sentiment and effective source count (for the decay score).
    w_sentiment_sum_7d: float = 0.0
    d_weight: float = 0.0
    d_sentiment_sum: float = 0.0
    d_sources: float = 0.0
    novelty_7d: Optional[float] = None

    @property
    def w_avg_sentiment(self) -> float:
        return self.w_sentiment_sum / self.w_total if self.w_total else 0.0

    @property
    def w_avg_sentiment_30d(self) -> float:
        return self.w_sentiment_sum_30d / self.w_recent_30d if self.w_recent_30d else 0.0

    @property
    def sentiment_shift(self) -> Optional[float]:
        return sentiment_shift(
            self.w_sentiment_sum_7d, self.w_recent_7d,
            self.w_sentiment_sum_30d - self.w_sentiment_sum_7d, self.w_prior_23d,
        )

    @property
    def growth_rate(self) -> float:
        expected_7d = self.prior_23d * RECENT_WINDOW_DAYS / PRIOR_WINDOW_DAYS
        if expected_7d > 0:
            return (self.recent_7d - expected_7d) / expected_7d
        return 1.0 if self.recent_7d > 0 else 0.0


def _stats_columns(mention_model, now: datetime) -> list:
    cutoff_7d = now - timedelta(days=RECENT_WINDOW_DAYS)
    cutoff_30d = now - timedelta(days=RECENT_WINDOW_DAYS + PRIOR_WINDOW_DAYS)
    weight = _mention_weight_expr(mention_model)
    in_7d = mention_model.mentioned_at >= cutoff_7d
    in_30d = mention_model.mentioned_at >= cutoff_30d
    in_prior = and_(mention_model.mentioned_at >= cutoff_30d, mention_model.mentioned_at < cutoff_7d)
    novelty_7d = (
        func.avg(case((in_7d, mention_model.novelty), else_=None))
        if hasattr(mention_model, "novelty")
        else null()
    )
    return [
        novelty_7d.label("novelty_7d"),
        func.count(mention_model.id).label("total"),
        func.sum(case((in_7d, 1), else_=0)).label("recent_7d"),
        func.sum(case((in_30d, 1), else_=0)).label("recent_30d"),
        func.sum(case((in_prior, 1), else_=0)).label("prior_23d"),
        func.avg(mention_model.sentiment_score).label("avg_sentiment"),
        func.count(distinct(mention_model.source_id)).label("unique_sources"),
        func.sum(weight).label("w_total"),
        func.sum(case((in_7d, weight), else_=0)).label("w_recent_7d"),
        func.sum(case((in_30d, weight), else_=0)).label("w_recent_30d"),
        func.sum(case((in_prior, weight), else_=0)).label("w_prior_23d"),
        func.sum(mention_model.sentiment_score * weight).label("w_sentiment_sum"),
        func.sum(case((in_30d, mention_model.sentiment_score * weight), else_=0)).label("w_sentiment_sum_30d"),
        func.count(distinct(case((in_30d, mention_model.source_id), else_=None))).label("unique_sources_30d"),
    ]


def _stats_from_row(row) -> MentionStats:
    return MentionStats(
        total=row.total or 0,
        recent_7d=row.recent_7d or 0,
        recent_30d=row.recent_30d or 0,
        prior_23d=row.prior_23d or 0,
        avg_sentiment=float(row.avg_sentiment or 0.0),
        unique_sources=row.unique_sources or 0,
        w_total=float(row.w_total or 0.0),
        w_recent_7d=float(row.w_recent_7d or 0.0),
        w_recent_30d=float(row.w_recent_30d or 0.0),
        w_prior_23d=float(row.w_prior_23d or 0.0),
        w_sentiment_sum=float(row.w_sentiment_sum or 0.0),
        w_sentiment_sum_30d=float(row.w_sentiment_sum_30d or 0.0),
        unique_sources_30d=row.unique_sources_30d or 0,
        novelty_7d=round(float(row.novelty_7d), 3) if getattr(row, "novelty_7d", None) is not None else None,
    )


class _Universe:
    """Cross-entity context a single score depends on: everyone's 30-day share of
    voice and the mention-weighted 30-day average sentiment across the whole set.
    Every score input is windowed: share of voice, sentiment and source diversity
    over the last 30 days, growth over the last 7 vs. the 23 before.

    The attention/sentiment/sources accessors are what a variant overrides to score
    the same formula over a different view of the mentions (see _DecayUniverse)."""

    @staticmethod
    def attention(s: MentionStats) -> float:
        return s.w_recent_30d

    @staticmethod
    def sentiment_sum(s: MentionStats) -> float:
        return s.w_sentiment_sum_30d

    @staticmethod
    def sources(s: MentionStats) -> float:
        return s.unique_sources_30d

    def __init__(self, stats: list[MentionStats]):
        total = sum(self.attention(s) for s in stats)
        self._total = total
        self.shares = [self.attention(s) / total if total else 0.0 for s in stats]
        self.market_avg_sentiment = sum(self.sentiment_sum(s) for s in stats) / total if total else 0.0

    def share(self, s: MentionStats) -> float:
        return self.attention(s) / self._total if self._total else 0.0

    def score(self, s: MentionStats) -> float:
        attention = self.attention(s)
        return _compute_score(
            freq_percentile=share_of_voice_percentile(self.share(s), self.shares) if attention else 0.0,
            recent_7d=s.w_recent_7d,
            prior_23d=s.w_prior_23d,
            avg_sentiment=self.sentiment_sum(s) / attention if attention else 0.0,
            total_mentions=attention,
            unique_sources=self.sources(s),
            market_avg_sentiment=self.market_avg_sentiment,
        )


class _DecayUniverse(_Universe):
    """Same score, but share of voice, sentiment and source diversity use
    recency-decayed weights instead of a hard 30-day window. Growth keeps its
    7-vs-23-day comparison, which is already a recency measure. Research only."""

    @staticmethod
    def attention(s: MentionStats) -> float:
        return s.d_weight

    @staticmethod
    def sentiment_sum(s: MentionStats) -> float:
        return s.d_sentiment_sum

    @staticmethod
    def sources(s: MentionStats) -> float:
        return s.d_sources


async def _refresh_momentum(
    db: AsyncSession, parent_model, mention_model, mention_fk_col, momentum_model, momentum_fk_name: str
) -> list[tuple]:
    """Recompute every parent's momentum row. Returns the label changes it made, as
    (parent_id, old_label, new_label, avg_sentiment)."""
    now = datetime.utcnow()
    transitions: list[tuple] = []

    parents = (await db.execute(select(parent_model))).scalars().all()

    rows = (
        await db.execute(
            select(mention_fk_col.label("parent_id"), *_stats_columns(mention_model, now))
            .join(Source, mention_model.source_id == Source.id)
            .where(counted_mention_filter(mention_model))
            .group_by(mention_fk_col)
        )
    ).all()
    stats_by_parent = {row.parent_id: _stats_from_row(row) for row in rows}
    universe = _Universe(list(stats_by_parent.values()))

    existing = (await db.execute(select(momentum_model))).scalars().all()
    momentum_by_parent = {getattr(m, momentum_fk_name): m for m in existing}

    for parent in parents:
        s = stats_by_parent.get(parent.id, MentionStats())
        new_label = sentiment_to_label(s.avg_sentiment)

        momentum = momentum_by_parent.get(parent.id)
        if momentum is None:
            momentum = momentum_model(**{momentum_fk_name: parent.id})
            db.add(momentum)

        if momentum.label and momentum.label != new_label:
            momentum.previous_label = momentum.label
            transitions.append((parent.id, momentum.label, new_label, s.avg_sentiment))
        momentum.label = new_label
        momentum.score = universe.score(s)
        momentum.mention_count = s.total
        momentum.mention_count_7d = s.recent_7d
        momentum.mention_count_30d = s.recent_30d
        momentum.mention_growth_rate = round(s.growth_rate, 3)
        momentum.avg_sentiment = round(s.avg_sentiment, 1)
        momentum.unique_sources = s.unique_sources
        if hasattr(momentum, "novelty_7d"):
            momentum.novelty_7d = s.novelty_7d
        momentum.computed_at = now

    await db.commit()
    return transitions


async def refresh_stock_momentum(db: AsyncSession) -> None:
    """Recompute momentum for all stocks, and notify on watchlist label changes."""
    transitions = await _refresh_momentum(db, Stock, StockMention, StockMention.stock_id, StockMomentum, "stock_id")
    # Imported here: alerts reaches momentum through signals.
    from app.services.alerts import record_label_changes
    try:
        await record_label_changes(db, transitions)
    except Exception:
        logger.exception("Recording signal label changes failed")
        await db.rollback()


async def refresh_theme_momentum(db: AsyncSession) -> None:
    """Recompute momentum for all themes."""
    await _refresh_momentum(db, Theme, ThemeMention, ThemeMention.theme_id, ThemeMomentum, "theme_id")


async def _trending_by_type_filter(
    db: AsyncSession,
    mention_model,
    parent_model,
    parent_id_col,
    mention_fk_col,
    type_filter,
    limit: int,
    offset: int,
    min_score: float,
    extra_filter=None,
) -> tuple[list[dict], int]:
    """Live-aggregate momentum for an arbitrary source-type filter without touching
    the precomputed momentum tables, which stay aggregate-across-everything."""
    now = datetime.utcnow()

    q = (
        select(parent_model, *_stats_columns(mention_model, now))
        .join(mention_model, mention_fk_col == parent_id_col)
        .join(Source, mention_model.source_id == Source.id)
        .where(type_filter, counted_mention_filter(mention_model))
        .group_by(parent_id_col)
    )
    if extra_filter is not None:
        q = q.where(extra_filter)

    rows = (await db.execute(q)).all()
    stats = [_stats_from_row(row) for row in rows]
    universe = _Universe(stats)

    results = []
    for row, s in zip(rows, stats):
        score = universe.score(s)
        if score < min_score:
            continue
        results.append(
            {
                "parent": row[0],
                "score": score,
                "mention_count": s.total,
                "mention_count_7d": s.recent_7d,
                "mention_count_30d": s.recent_30d,
                "mention_growth_rate": round(s.growth_rate, 3),
                "avg_sentiment": round(s.avg_sentiment, 1),
                "unique_sources": s.unique_sources,
                "novelty_7d": s.novelty_7d,
                "ai_summary": None,
                "computed_at": now,
            }
        )

    results.sort(key=lambda r: r["score"], reverse=True)
    total_count = len(results)
    return results[offset:offset + limit], total_count


def _category_type_filter(category: str):
    if category == "filing":
        return Source.type.in_(FILING_SOURCE_TYPES)
    return Source.type.notin_(FILING_SOURCE_TYPES)


async def get_trending_stocks_by_category(
    db: AsyncSession, category: str, limit: int = 50, offset: int = 0, min_score: float = 0.0
) -> tuple[list[dict], int]:
    return await _trending_by_type_filter(
        db, StockMention, Stock, Stock.id, StockMention.stock_id,
        _category_type_filter(category), limit, offset, min_score,
    )


async def get_trending_themes_by_category(
    db: AsyncSession, category: str, limit: int = 50, offset: int = 0, min_score: float = 0.0
) -> tuple[list[dict], int]:
    return await _trending_by_type_filter(
        db, ThemeMention, Theme, Theme.id, ThemeMention.theme_id,
        _category_type_filter(category), limit, offset, min_score,
        extra_filter=Theme.is_tracked.is_(True),
    )


async def get_trending_stocks_by_channel(
    db: AsyncSession, channel: str, limit: int = 50, offset: int = 0, min_score: float = 0.0
) -> tuple[list[dict], int]:
    types = MEDIA_CHANNEL_SOURCE_TYPES[channel]
    return await _trending_by_type_filter(
        db, StockMention, Stock, Stock.id, StockMention.stock_id,
        Source.type.in_(types), limit, offset, min_score,
    )


async def get_trending_themes_by_channel(
    db: AsyncSession, channel: str, limit: int = 50, offset: int = 0, min_score: float = 0.0
) -> tuple[list[dict], int]:
    types = MEDIA_CHANNEL_SOURCE_TYPES[channel]
    return await _trending_by_type_filter(
        db, ThemeMention, Theme, Theme.id, ThemeMention.theme_id,
        Source.type.in_(types), limit, offset, min_score,
        extra_filter=Theme.is_tracked.is_(True),
    )


async def get_stock_mention_breakdown(db: AsyncSession, stock_id) -> dict:
    """Per-category (filing vs. media) mention count, sentiment, and source diversity
    for a single stock — used on the stock landing page."""
    breakdown = {}
    for category in ("filing", "media"):
        type_filter = (
            Source.type.in_(FILING_SOURCE_TYPES)
            if category == "filing"
            else Source.type.notin_(FILING_SOURCE_TYPES)
        )
        q = (
            select(
                func.count(StockMention.id).label("total"),
                func.avg(StockMention.sentiment_score).label("avg_sentiment"),
                func.count(distinct(StockMention.source_id)).label("unique_sources"),
            )
            .join(Source, StockMention.source_id == Source.id)
            .where(StockMention.stock_id == stock_id, type_filter, counted_mention_filter(StockMention))
        )
        row = (await db.execute(q)).one()
        breakdown[category] = {
            "mention_count": row.total or 0,
            "avg_sentiment": round(row.avg_sentiment or 0.0, 1),
            "unique_sources": row.unique_sources or 0,
        }
    return breakdown


async def get_stock_self_vs_external_breakdown(db: AsyncSession, stock_id) -> dict:
    """Mention count, sentiment, and source diversity split by self-mention (the company
    talking about itself in its own filing) vs. external (mentioned by someone else, or
    in general media) -- used on the stock landing page to show how much of a stock's
    apparent momentum is the company's own press releases vs. independent coverage."""
    breakdown = {}
    for key, is_self in (("self", True), ("external", False)):
        q = (
            select(
                func.count(StockMention.id).label("total"),
                func.avg(StockMention.sentiment_score).label("avg_sentiment"),
                func.count(distinct(StockMention.source_id)).label("unique_sources"),
            )
            .join(Source, StockMention.source_id == Source.id)
            .where(
                StockMention.stock_id == stock_id,
                StockMention.is_self_mention.is_(is_self),
                counted_mention_filter(StockMention),
            )
        )
        row = (await db.execute(q)).one()
        breakdown[key] = {
            "mention_count": row.total or 0,
            "avg_sentiment": round(row.avg_sentiment or 0.0, 1),
            "unique_sources": row.unique_sources or 0,
        }
    return breakdown


# Watchlist ranges, in trailing days. "all" keeps the lifetime totals the page
# originally showed; the windowed ranges are what make the page answer "what
# changed" rather than "what has ever happened".
WATCHLIST_RANGES: dict[str, Optional[int]] = {
    "7d": 7,
    "30d": 30,
    "all": None,
}
DEFAULT_WATCHLIST_RANGE = "7d"


def _empty_basket() -> dict:
    return {
        "mention_count": 0,
        "avg_sentiment": 0.0,
        "unique_sources": 0,
        "prior_mention_count": 0,
        "mention_delta": 0,
    }


def empty_basket_breakdown() -> dict:
    return {name: _empty_basket() for name in WATCHLIST_BASKETS}


# Reverse index: Source.type -> basket name. Built once so the batched query can
# tag every row in Python instead of running one query per (stock, basket) pair.
_SOURCE_TYPE_TO_BASKET: dict[str, str] = {
    source_type: basket
    for basket, source_types in WATCHLIST_BASKETS.items()
    for source_type in source_types
}


async def get_watchlist_baskets(
    db: AsyncSession,
    stock_ids: list,
    range_: str = DEFAULT_WATCHLIST_RANGE,
) -> dict:
    """Per-basket mention count, sentiment and source diversity for MANY stocks at
    once, restricted to a trailing window and paired with the preceding window of
    equal length so each basket can show a delta.

    Two queries total regardless of watchlist size -- one for the current window,
    one for the prior -- replacing the 4-queries-per-ticker fan-out this used to do.

    A watchlist's job is to show what changed, so the default range is trailing 7
    days; range="all" restores lifetime totals, which have no meaningful prior
    period and therefore report a zero delta.
    """
    if not stock_ids:
        return {}

    days = WATCHLIST_RANGES.get(range_, WATCHLIST_RANGES[DEFAULT_WATCHLIST_RANGE])
    basket_types = tuple(_SOURCE_TYPE_TO_BASKET)

    def _aggregate(start: Optional[datetime], end: Optional[datetime]):
        q = (
            select(
                StockMention.stock_id,
                Source.type,
                func.count(StockMention.id).label("total"),
                func.avg(StockMention.sentiment_score).label("avg_sentiment"),
                func.count(distinct(StockMention.source_id)).label("unique_sources"),
            )
            .join(Source, StockMention.source_id == Source.id)
            .where(
                StockMention.stock_id.in_(stock_ids),
                Source.type.in_(basket_types),
                counted_mention_filter(StockMention),
            )
            .group_by(StockMention.stock_id, Source.type)
        )
        if start is not None:
            q = q.where(StockMention.mentioned_at >= start)
        if end is not None:
            q = q.where(StockMention.mentioned_at < end)
        return q

    out = {sid: empty_basket_breakdown() for sid in stock_ids}

    now = datetime.utcnow()
    current_start = now - timedelta(days=days) if days else None

    # Current window. Several source types can map to one basket (news ->
    # news/cnbc/bloomberg), so rows are folded together per basket: counts and
    # unique sources add, sentiment is re-weighted by count rather than averaged
    # of averages, which would let a 1-mention source outvote a 50-mention one.
    weighted: dict = {}
    for sid, source_type, total, avg_sentiment, unique_sources in (
        await db.execute(_aggregate(current_start, None))
    ).all():
        basket = _SOURCE_TYPE_TO_BASKET.get(source_type)
        if basket is None or sid not in out:
            continue
        entry = out[sid][basket]
        entry["mention_count"] += total or 0
        entry["unique_sources"] += unique_sources or 0
        acc = weighted.setdefault((sid, basket), [0.0, 0])
        acc[0] += (avg_sentiment or 0.0) * (total or 0)
        acc[1] += total or 0

    for (sid, basket), (sentiment_sum, count) in weighted.items():
        out[sid][basket]["avg_sentiment"] = round(sentiment_sum / count, 1) if count else 0.0

    # Prior window of equal length, purely for the delta. Skipped for range="all".
    if days:
        prior_start = now - timedelta(days=days * 2)
        for sid, source_type, total, _avg, _uniq in (
            await db.execute(_aggregate(prior_start, current_start))
        ).all():
            basket = _SOURCE_TYPE_TO_BASKET.get(source_type)
            if basket is None or sid not in out:
                continue
            out[sid][basket]["prior_mention_count"] += total or 0

        for sid in out:
            for basket in out[sid].values():
                basket["mention_delta"] = basket["mention_count"] - basket["prior_mention_count"]

    return out


# Bucket granularity and lookback window per chart range — daily buckets get noisy
# past a few months, so wider ranges roll up to weekly/monthly.
MENTION_HISTORY_RANGES = {
    "1mo": (30, "day"),
    "3mo": (90, "day"),
    "6mo": (180, "week"),
    "1y": (365, "week"),
    "5y": (1825, "month"),
}


async def get_stock_mention_history(db: AsyncSession, stock_id, range_: str = "6mo") -> list[dict]:
    """Mention count + average sentiment over time for a stock, bucketed from raw
    StockMention timestamps — lets the narrative momentum chart show when a story
    built, not just where it stands today."""
    days, granularity = MENTION_HISTORY_RANGES.get(range_, MENTION_HISTORY_RANGES["6mo"])
    cutoff = datetime.utcnow() - timedelta(days=days)

    bucket = func.date_trunc(granularity, StockMention.mentioned_at)
    q = (
        select(
            bucket.label("bucket"),
            func.count(StockMention.id).label("mention_count"),
            func.avg(StockMention.sentiment_score).label("avg_sentiment"),
        )
        .join(Source, StockMention.source_id == Source.id)
        .where(StockMention.stock_id == stock_id, StockMention.mentioned_at >= cutoff, counted_mention_filter(StockMention))
        .group_by(bucket)
        .order_by(bucket)
    )
    rows = (await db.execute(q)).all()
    return [
        {
            "date": row.bucket.date().isoformat(),
            "mention_count": row.mention_count,
            "avg_sentiment": round(row.avg_sentiment or 0.0, 1),
        }
        for row in rows
    ]


async def get_theme_mention_breakdown(db: AsyncSession, theme_id) -> dict:
    """Per-category (filing vs. media) mention count, sentiment, and source diversity
    for a single theme — used on the theme landing page."""
    breakdown = {}
    for category in ("filing", "media"):
        type_filter = (
            Source.type.in_(FILING_SOURCE_TYPES)
            if category == "filing"
            else Source.type.notin_(FILING_SOURCE_TYPES)
        )
        q = (
            select(
                func.count(ThemeMention.id).label("total"),
                func.avg(ThemeMention.sentiment_score).label("avg_sentiment"),
                func.count(distinct(ThemeMention.source_id)).label("unique_sources"),
            )
            .join(Source, ThemeMention.source_id == Source.id)
            .where(ThemeMention.theme_id == theme_id, type_filter, counted_mention_filter(ThemeMention))
        )
        row = (await db.execute(q)).one()
        breakdown[category] = {
            "mention_count": row.total or 0,
            "avg_sentiment": round(row.avg_sentiment or 0.0, 1),
            "unique_sources": row.unique_sources or 0,
        }
    return breakdown


async def get_stock_mention_contexts(db: AsyncSession, stock_id, category: str, limit: int = 6) -> list[str]:
    """Sample of recent mention context quotes for one category, used to ground the
    narrative-synthesis prompt in what was actually said rather than just aggregate scores."""
    type_filter = (
        Source.type.in_(FILING_SOURCE_TYPES)
        if category == "filing"
        else Source.type.notin_(FILING_SOURCE_TYPES)
    )
    q = (
        select(StockMention.context)
        .join(Source, StockMention.source_id == Source.id)
        .where(
            StockMention.stock_id == stock_id, type_filter, scored_source_filter(),
            StockMention.context.isnot(None),
        )
        .order_by(desc(StockMention.mentioned_at))
        .limit(limit)
    )
    rows = (await db.execute(q)).all()
    return [row[0] for row in rows if row[0]]


async def get_top_stocks_for_theme(db: AsyncSession, theme_id, limit: int = 8) -> list[dict]:
    """Stocks most often mentioned in the same sources as this theme (co-mention count)."""
    q = (
        select(
            Stock.ticker,
            Stock.company_name,
            func.count(distinct(StockMention.source_id)).label("co_mentions"),
        )
        .join(StockMention, StockMention.stock_id == Stock.id)
        .join(ThemeMention, ThemeMention.source_id == StockMention.source_id)
        .join(Source, Source.id == StockMention.source_id)
        .where(ThemeMention.theme_id == theme_id, scored_source_filter())
        .group_by(Stock.id)
        .order_by(desc("co_mentions"))
        .limit(limit)
    )
    rows = (await db.execute(q)).all()
    return [
        {"ticker": row.ticker, "company_name": row.company_name, "co_mentions": row.co_mentions}
        for row in rows
    ]


async def refresh_market_data_cache(db: AsyncSession) -> None:
    """Fetch and cache current price + market cap for all stocks with a momentum record.
    Called on a slow schedule — not during per-source processing to avoid hammering Yahoo
    Finance on every new ingest."""
    from app.services import market_data as _market_data

    rows = (await db.execute(
        select(Stock, StockMomentum).join(StockMomentum, Stock.id == StockMomentum.stock_id)
        # A symbol that belongs to another company would be priced as that company.
        .where(or_(Stock.symbol_status == "ok", Stock.symbol_status.is_(None)))
    )).all()

    for stock, momentum in rows:
        md = None
        # Yahoo's unofficial API is flaky under sequential batch load -- a None
        # result here is far more often a transient hiccup than a real "no data,"
        # so retry a couple times before treating it as one.
        for attempt in range(3):
            try:
                md = await _market_data.fetch_market_data(stock.ticker)
            except Exception:
                md = None
            if md and md.get("current_price"):
                break
            if attempt < 2:
                await asyncio.sleep(1.0)

        price = md.get("current_price") if md else None
        if price:
            stock.is_public = True
            momentum.current_price = price
            momentum.market_cap = md.get("market_cap")
        elif stock.is_public is None:
            # Never successfully fetched before -- safe to mark as no-data.
            # Will flip to True automatically once/if a fetch succeeds.
            stock.is_public = False
        # else: this stock previously had a confirmed status (public with a
        # price, or confirmed private/delisted) -- leave it alone rather than
        # let one more failed fetch wipe out or flap a previously-good value.

        await asyncio.sleep(0.25)

    await db.commit()


async def get_stock_momentum_extras(db: AsyncSession, stock_ids: list) -> dict:
    """Batch-fetch previous_label, current_price, market_cap from StockMomentum for a
    list of stock IDs — used to enrich live-aggregate trending query results."""
    if not stock_ids:
        return {}
    q = select(
        StockMomentum.stock_id,
        StockMomentum.previous_label,
        StockMomentum.current_price,
        StockMomentum.market_cap,
    ).where(StockMomentum.stock_id.in_(stock_ids))
    rows = (await db.execute(q)).all()
    return {
        row.stock_id: {
            "previous_label": row.previous_label,
            "current_price": row.current_price,
            "market_cap": row.market_cap,
        }
        for row in rows
    }


async def get_theme_momentum_extras(db: AsyncSession, theme_ids: list) -> dict:
    """Batch-fetch previous_label from ThemeMomentum for a list of theme IDs -- used to
    enrich live-aggregate trending query results, same purpose as get_stock_momentum_extras."""
    if not theme_ids:
        return {}
    q = select(ThemeMomentum.theme_id, ThemeMomentum.previous_label).where(
        ThemeMomentum.theme_id.in_(theme_ids)
    )
    rows = (await db.execute(q)).all()
    return {row.theme_id: {"previous_label": row.previous_label} for row in rows}


# --- narrative fields for the stocks list -----------------------------------
#
# Four batch loaders, each taking every stock id on the page in one query rather
# than per row: the list renders 100 stocks, so anything per-row would be 100
# round trips.

_MIX_FILING = set(FILING_SOURCE_TYPES)


async def load_stock_themes(db: AsyncSession, stock_ids: list, per_stock: int = 3) -> dict:
    """Top themes per stock by co-mention count, keyed by stock id.

    Co-mention means the theme and the stock were named in the same source, which
    is the same relationship /themes already uses in the other direction (see
    get_top_stocks_for_theme). It is an association, not a claim that the theme
    moved the stock."""
    if not stock_ids:
        return {}

    q = (
        select(
            StockMention.stock_id,
            Theme.name,
            func.count(distinct(StockMention.source_id)).label("co"),
        )
        .join(ThemeMention, ThemeMention.source_id == StockMention.source_id)
        .join(Theme, Theme.id == ThemeMention.theme_id)
        .join(Source, Source.id == StockMention.source_id)
        .where(StockMention.stock_id.in_(stock_ids), scored_source_filter())
        .group_by(StockMention.stock_id, Theme.name)
        .order_by(StockMention.stock_id, desc("co"))
    )
    rows = (await db.execute(q)).all()

    out: dict = {}
    for sid, name, _co in rows:
        bucket = out.setdefault(sid, [])
        if len(bucket) < per_stock:
            bucket.append(name)
    return out


async def load_stock_summaries(db: AsyncSession, stock_ids: list) -> dict:
    """One representative sentence per stock, taken from its mentions.

    This is a real extracted sentence, not a generated summary: stock_momentum.
    ai_summary exists but is written by nothing, so there is no LLM-authored text
    to serve. Picking actual source text keeps the column honest -- the caller
    prefers ai_summary when it is ever populated, and falls back to this.

    Chooses the most opinionated recent mention: strongest absolute sentiment
    first, then newest. A neutral "X was mentioned as a competitor to Y" says
    nothing about why a stock is moving, so it loses to anything with a view."""
    if not stock_ids:
        return {}

    ranked = (
        select(
            StockMention.stock_id,
            StockMention.context,
            func.row_number()
            .over(
                partition_by=StockMention.stock_id,
                order_by=(
                    desc(func.abs(StockMention.sentiment_score)),
                    desc(StockMention.mentioned_at),
                ),
            )
            .label("rn"),
        )
        .join(Source, Source.id == StockMention.source_id)
        .where(
            StockMention.stock_id.in_(stock_ids),
            scored_source_filter(),
            StockMention.context.isnot(None),
            StockMention.context != "",
            # A company's own press release describing itself is not an outside
            # read on why it is moving.
            StockMention.is_self_mention.is_(False),
        )
        .subquery()
    )

    rows = (await db.execute(select(ranked.c.stock_id, ranked.c.context).where(ranked.c.rn == 1))).all()
    return {sid: ctx.strip() for sid, ctx in rows if ctx and ctx.strip()}


async def load_source_mix(db: AsyncSession, stock_ids: list) -> dict:
    """Mention counts split into filings / media, keyed by stock id.

    Excluded channels (Reddit) are dropped entirely; everything else that is not a
    filing counts as media."""
    if not stock_ids:
        return {}

    q = (
        select(StockMention.stock_id, Source.type, func.count())
        .join(Source, Source.id == StockMention.source_id)
        .where(StockMention.stock_id.in_(stock_ids), scored_source_filter())
        .group_by(StockMention.stock_id, Source.type)
    )
    rows = (await db.execute(q)).all()

    out: dict = {}
    for sid, stype, n in rows:
        if is_excluded_source_type(stype):
            continue
        mix = out.setdefault(sid, {"filings": 0, "media": 0})
        if stype in _MIX_FILING:
            mix["filings"] += n
        else:
            mix["media"] += n
    return out
