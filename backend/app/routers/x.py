from datetime import date as date_cls, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc, distinct

from app.config import settings
from app.database import get_db
from app.models.models import XFeed, Source, Stock, StockMention, XDailyDigest
from app.schemas.schemas import (
    XFeedAddRequest,
    XFeedResponse,
    XFeedListResponse,
    XFeedDetailResponse,
    XPostResponse,
    XTopTicker,
    XOverviewResponse,
    XStatusResponse,
    XDigestResponse,
    XDigestDay,
    XDigestListResponse,
    IngestionPauseRequest,
    IngestionPauseResponse,
)
from app.services.ingestion_pause import is_paused, set_paused
from app.services import x as x_service
from app.services.reliability import DEFAULT_HORIZON, channel_track_record
from app.services.market_calendar import is_trading_day, recent_trading_days
from app.services import x_digest
from app.tasks.x_poll import poll_x_feed

router = APIRouter(prefix="/x", tags=["x"])

# How far back the overview page's "what is X talking about" panel looks.
TRAILING_DAYS = 7
TOP_TICKERS_LIMIT = 3

_KINDS = ("account", "search")


async def _top_tickers(
    db: AsyncSession,
    *,
    channels: list[str] | None = None,
    since: datetime | None = None,
    limit: int = 10,
) -> list[XTopTicker]:
    """Tickers mentioned by X posts, most-mentioned first. Mirrors the Reddit
    version so both landing pages rank on identical terms."""
    q = (
        select(
            Stock.ticker,
            Stock.company_name,
            Stock.symbol_status,
            func.count(StockMention.id).label("mention_count"),
            func.count(distinct(StockMention.source_id)).label("unique_posts"),
            func.avg(StockMention.sentiment_score).label("avg_sentiment"),
        )
        .join(Source, StockMention.source_id == Source.id)
        .join(Stock, StockMention.stock_id == Stock.id)
        .where(Source.type == "x")
        .group_by(Stock.id, Stock.ticker, Stock.company_name, Stock.symbol_status)
        .order_by(desc("mention_count"), desc("unique_posts"))
        .limit(limit)
    )
    if channels is not None:
        q = q.where(Source.channel.in_(channels))
    if since is not None:
        q = q.where(StockMention.mentioned_at >= since)

    rows = (await db.execute(q)).all()
    return [
        XTopTicker(
            ticker=row.ticker,
            company_name=row.company_name,
            symbol_status=row.symbol_status,
            mention_count=row.mention_count or 0,
            unique_posts=row.unique_posts or 0,
            avg_sentiment=round(row.avg_sentiment, 2) if row.avg_sentiment is not None else None,
        )
        for row in rows
    ]


async def _build_response(db: AsyncSession, feed: XFeed) -> XFeedResponse:
    count = (
        await db.execute(select(func.count(Source.id)).where(Source.channel == feed.label))
    ).scalar() or 0
    return XFeedResponse(
        id=feed.id,
        kind=feed.kind,
        value=feed.value,
        label=feed.label,
        last_polled_at=feed.last_polled_at,
        created_at=feed.created_at,
        post_count=count,
    )


async def _get_feed_or_404(db: AsyncSession, feed_id: str) -> XFeed:
    feed = (await db.execute(select(XFeed).where(XFeed.id == feed_id))).scalar_one_or_none()
    if feed is None:
        raise HTTPException(status_code=404, detail="Feed not found")
    return feed


@router.get("", response_model=XFeedListResponse)
async def list_feeds(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(XFeed).order_by(desc(XFeed.created_at)))
    feeds = result.scalars().all()
    return {
        "feeds": [await _build_response(db, f) for f in feeds],
        "configured": settings.has_x,
    }


@router.get("/status", response_model=XStatusResponse)
async def get_status():
    """Probe the configured bearer token so the UI can distinguish 'no token',
    'bad token', and 'working' without waiting for a poll to fail."""
    result = await x_service.verify_credentials()
    return XStatusResponse(
        configured=result.get("configured", False),
        ok=result.get("ok", False),
        detail=result.get("detail", ""),
        rate_limited=result.get("rate_limited", False),
        reset_at=result.get("reset_at"),
    )


@router.get("/overview", response_model=XOverviewResponse)
async def get_overview(db: AsyncSession = Depends(get_db)):
    """Everything the X landing page needs: tracked feeds plus the tickers X has
    been talking about over the trailing week."""
    result = await db.execute(select(XFeed).order_by(desc(XFeed.created_at)))
    feeds = [await _build_response(db, f) for f in result.scalars().all()]

    since = datetime.utcnow() - timedelta(days=TRAILING_DAYS)
    return XOverviewResponse(
        feeds=feeds,
        total_posts=sum(f.post_count for f in feeds),
        top_tickers_7d=await _top_tickers(db, since=since, limit=TOP_TICKERS_LIMIT),
        trailing_days=TRAILING_DAYS,
        paused=await is_paused(db, "x"),
        configured=settings.has_x,
    )


@router.put("/ingestion", response_model=IngestionPauseResponse)
async def set_ingestion_paused(request: IngestionPauseRequest, db: AsyncSession = Depends(get_db)):
    """Pause or resume scheduled polling for every X feed. Feeds stay
    subscribed; a manual "poll now" on a single feed still works while paused."""
    paused = await set_paused(db, "x", request.paused)
    return IngestionPauseResponse(platform="x", paused=paused)


@router.post("", response_model=XFeedResponse, status_code=201)
async def add_feed(request: XFeedAddRequest, db: AsyncSession = Depends(get_db)):
    kind = (request.kind or "account").strip().lower()
    if kind not in _KINDS:
        raise HTTPException(status_code=400, detail=f"kind must be one of {', '.join(_KINDS)}")

    value = request.value.strip()
    if not value:
        raise HTTPException(status_code=400, detail="A handle or search query is required")

    if kind == "account":
        value = x_service.normalize_handle(value)
        if not x_service.valid_handle(value):
            raise HTTPException(
                status_code=400,
                detail="Invalid X handle (letters, numbers and underscore, up to 15 characters)",
            )
        label = f"@{value}"
    else:
        label = (request.label or "").strip() or f"X search: {value[:60]}"

    existing = await db.execute(
        select(XFeed).where(XFeed.kind == kind, XFeed.value == value)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Already tracking this feed")

    # The channel label is the reliability grouping key, so two feeds sharing one
    # label would silently pool their track records.
    if (await db.execute(select(XFeed).where(XFeed.label == label))).scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="A feed with this label already exists; choose another label")

    feed = XFeed(kind=kind, value=value, label=label)
    db.add(feed)
    await db.commit()
    await db.refresh(feed)
    return await _build_response(db, feed)


# How many trading days back the day picker offers.
DIGEST_HISTORY_DAYS = 10


@router.get("/digest/days", response_model=XDigestListResponse)
async def list_digest_days(db: AsyncSession = Depends(get_db)):
    """Recent trading days for the digest day picker, newest first, each flagged with
    whether a recap exists and how many posts landed that day. Weekends and market
    holidays are omitted entirely -- there is no market day to recap."""
    days = recent_trading_days(date_cls.today(), DIGEST_HISTORY_DAYS)

    have = {
        d for (d,) in (
            await db.execute(
                select(XDailyDigest.digest_date).where(XDailyDigest.digest_date.in_(days))
            )
        ).all()
    }

    when = func.coalesce(Source.published_at, Source.created_at)
    counts = dict(
        (
            await db.execute(
                select(func.date(when), func.count(Source.id))
                .where(Source.type == "x", func.date(when).in_(days))
                .group_by(func.date(when))
            )
        ).all()
    )

    return XDigestListResponse(
        days=[
            XDigestDay(
                digest_date=d,
                has_digest=d in have,
                post_count=int(counts.get(d, 0) or 0),
            )
            for d in days
        ]
    )


@router.get("/digest", response_model=XDigestResponse)
async def get_digest(
    day: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to the most recent trading day"),
    generate: bool = Query(False, description="Write the recap now if it does not exist yet"),
    db: AsyncSession = Depends(get_db),
):
    """One trading day's recap. Defaults to the latest trading day. Non-trading days
    are rejected rather than silently redirected, so the caller knows why."""
    if day:
        try:
            target = date_cls.fromisoformat(day)
        except ValueError:
            raise HTTPException(status_code=400, detail="day must be YYYY-MM-DD")
        if not is_trading_day(target):
            raise HTTPException(
                status_code=400,
                detail=f"{target.isoformat()} is a weekend or market holiday — no recap is generated for non-trading days",
            )
    else:
        target = recent_trading_days(date_cls.today(), 1)[0]

    row = (
        await db.execute(select(XDailyDigest).where(XDailyDigest.digest_date == target))
    ).scalar_one_or_none()

    if row is None and generate:
        row = await x_digest.generate_digest(db, target)

    if row is None:
        return XDigestResponse(digest_date=target, available=False)

    return XDigestResponse(
        digest_date=row.digest_date,
        summary=row.summary,
        post_count=row.post_count,
        mention_count=row.mention_count,
        top_tickers=row.top_tickers or [],
        generated_at=row.generated_at,
        available=True,
    )


@router.post("/digest/generate", response_model=XDigestResponse)
async def generate_digest_now(
    day: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to the most recent trading day"),
    force: bool = Query(False, description="Rewrite even if a recap already exists"),
    db: AsyncSession = Depends(get_db),
):
    """Write a day's recap on demand. Costs one OpenAI call; no X reads, since it
    works from extractions already stored."""
    if day:
        try:
            target = date_cls.fromisoformat(day)
        except ValueError:
            raise HTTPException(status_code=400, detail="day must be YYYY-MM-DD")
    else:
        target = recent_trading_days(date_cls.today(), 1)[0]

    if not is_trading_day(target):
        raise HTTPException(status_code=400, detail="Recaps are only generated for trading days")

    row = await x_digest.generate_digest(db, target, force=force)
    if row is None:
        return XDigestResponse(digest_date=target, available=False)
    return XDigestResponse(
        digest_date=row.digest_date,
        summary=row.summary,
        post_count=row.post_count,
        mention_count=row.mention_count,
        top_tickers=row.top_tickers or [],
        generated_at=row.generated_at,
        available=True,
    )


@router.get("/{feed_id}", response_model=XFeedDetailResponse)
async def get_feed(feed_id: str, db: AsyncSession = Depends(get_db)):
    """One X feed's landing page: its ingested posts, newest first, each with its AI
    summary embedded, plus the tickers this feed talks about most."""
    feed = await _get_feed_or_404(db, feed_id)
    base = await _build_response(db, feed)

    sources_result = await db.execute(
        select(Source)
        .where(Source.channel == feed.label)
        .order_by(desc(func.coalesce(Source.published_at, Source.created_at)))
    )
    posts = [
        XPostResponse(
            id=source.id,
            title=source.title,
            url=source.url,
            published_at=source.published_at,
            created_at=source.created_at,
            status=source.status,
            error_message=source.error_message,
            summary=(source.source_metadata or {}).get("summary"),
            handle=(source.source_metadata or {}).get("x_handle"),
            like_count=(source.source_metadata or {}).get("x_like_count"),
            repost_count=(source.source_metadata or {}).get("x_repost_count"),
        )
        for source in sources_result.scalars().all()
    ]

    return XFeedDetailResponse(
        **base.model_dump(),
        posts=posts,
        top_tickers=await _top_tickers(db, channels=[feed.label]),
    )


@router.get("/{feed_id}/track-record")
async def get_feed_track_record(
    feed_id: str,
    horizon: int = Query(DEFAULT_HORIZON, ge=1, le=250, description="Trading days after a call over which it is judged"),
    db: AsyncSession = Depends(get_db),
):
    """This feed's scored calls -- how often this account was actually right,
    computed the same way podcast and subreddit track records are."""
    feed = await _get_feed_or_404(db, feed_id)
    return await channel_track_record(db, feed.label, horizon=horizon)


@router.delete("/{feed_id}", status_code=204)
async def remove_feed(feed_id: str, db: AsyncSession = Depends(get_db)):
    feed = await _get_feed_or_404(db, feed_id)
    await db.delete(feed)
    await db.commit()


@router.post("/{feed_id}/poll")
async def poll_now(feed_id: str, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    await _get_feed_or_404(db, feed_id)
    if not settings.has_x:
        raise HTTPException(
            status_code=400,
            detail="No X bearer token configured. Add X_BEARER_TOKEN to backend/.env and restart.",
        )
    background_tasks.add_task(poll_x_feed, feed_id)
    return {"status": "started", "detail": "Fetching new posts in the background"}
