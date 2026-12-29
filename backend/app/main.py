import asyncio
import logging
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import settings
from app.database import engine, Base, AsyncSessionLocal
from app.routers import ingest, stocks, themes, sources, sec, watchlist, podcasts, reddit, research, insiders, x, alerts, stories, summary, early_access
from app.routers import newsletters
from app.tasks.sec_scan import scan_all_sp500
from app.tasks.podcast_poll import poll_all_feeds
from app.tasks.newsletter_poll import poll_newsletters
from app.tasks.reddit_poll import poll_all_subreddits
from app.tasks.x_poll import poll_all_x_feeds
from app.models.models import RedditFeed
from sqlalchemy import select

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_DEFAULT_SUBREDDITS = ["stocks", "wallstreetbets"]


async def _seed_reddit_feeds() -> None:
    async with AsyncSessionLocal() as db:
        for sub in _DEFAULT_SUBREDDITS:
            existing = (await db.execute(select(RedditFeed).where(RedditFeed.subreddit == sub))).scalar_one_or_none()
            if existing is None:
                db.add(RedditFeed(subreddit=sub))
        await db.commit()
    logger.info("Reddit feeds seeded")


async def _evaluate_watchlist_signals(reason: str) -> None:
    """Re-run the divergence detectors for every watchlist name. Insider trades and
    prices arrive outside source processing, so they need their own pass."""
    from app.services.alerts import evaluate_signal_alerts
    try:
        async with AsyncSessionLocal() as db:
            raised = await evaluate_signal_alerts(db)
        logger.info("Watchlist signal alerts after %s: %d raised", reason, raised)
    except Exception:
        logger.exception("Watchlist signal evaluation after %s failed", reason)


async def _periodic_sec_scan():
    # Sleep before the first run so dev-server reloads don't trigger an
    # immediate full S&P 500 scan; use the /api/sec/scan endpoint to test on demand.
    from app.services.insiders import scan_insider_transactions
    from app.tasks.sec_scan import recent_window_since
    while True:
        await asyncio.sleep(settings.sec_scan_interval_hours * 3600)
        try:
            await scan_all_sp500()
        except Exception:
            logger.exception("Periodic SEC scan failed")
        try:
            await scan_insider_transactions(recent_window_since(10))
        except Exception:
            logger.exception("Periodic insider scan failed")
        await _evaluate_watchlist_signals("insider scan")


async def _periodic_podcast_poll():
    # Same reload-safety reasoning as _periodic_sec_scan: sleep first, use
    # POST /api/podcasts/{id}/poll to check a feed on demand instead.
    while True:
        await asyncio.sleep(settings.podcast_poll_interval_minutes * 60)
        try:
            await poll_all_feeds()
        except Exception:
            logger.exception("Periodic podcast poll failed")


async def _periodic_reddit_poll():
    while True:
        await asyncio.sleep(settings.reddit_poll_interval_minutes * 60)
        try:
            await poll_all_subreddits()
        except Exception:
            logger.exception("Periodic Reddit poll failed")


async def _periodic_x_poll():
    while True:
        await asyncio.sleep(settings.x_poll_interval_minutes * 60)
        try:
            await poll_all_x_feeds()
        except Exception:
            logger.exception("Periodic X poll failed")


async def _periodic_newsletter_poll():
    # Check on demand with: python -m app.tasks.newsletter_poll
    while True:
        await asyncio.sleep(settings.newsletter_poll_interval_minutes * 60)
        try:
            await poll_newsletters()
        except Exception:
            logger.exception("Periodic newsletter poll failed")


async def _periodic_market_data_refresh():
    from app.services.momentum import refresh_market_data_cache
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as db:
                await refresh_market_data_cache(db)
            logger.info("Market data cache refreshed")
        except Exception:
            logger.exception("Periodic market data refresh failed")


async def _periodic_research_refresh():
    """Daily, and soon after startup when prices have fallen behind. Waiting a full day
    first meant a server restarted every day never refreshed at all."""
    from app.services.research import prices_are_stale, refresh_research
    last_run: datetime | None = None
    wait = 60
    while True:
        await asyncio.sleep(wait)
        wait = 3600
        try:
            async with AsyncSessionLocal() as db:
                if last_run is not None:
                    if datetime.utcnow() - last_run < timedelta(hours=24):
                        continue
                elif not await prices_are_stale(db):
                    continue
                result = await refresh_research(db)
            last_run = datetime.utcnow()        # only on success; a failure retries in an hour
            logger.info(f"Research data refreshed: {result}")
        except Exception:
            logger.exception("Periodic research refresh failed")
        await _evaluate_watchlist_signals("research refresh")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables on startup (for dev; use alembic in prod)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database ready")

    await _seed_reddit_feeds()
    tasks = []
    if settings.enable_auto_sec_scan:
        tasks.append(asyncio.create_task(_periodic_sec_scan()))
        logger.info(f"Auto SEC scan enabled: checking for new S&P 500 filings every {settings.sec_scan_interval_hours}h")
    else:
        logger.info("Auto SEC scan disabled (ENABLE_AUTO_SEC_SCAN not set); use POST /api/sec/scan on demand")

    if settings.enable_auto_ingest:
        tasks += [
            asyncio.create_task(_periodic_podcast_poll()),
            asyncio.create_task(_periodic_reddit_poll()),
            asyncio.create_task(_periodic_x_poll()),
            asyncio.create_task(_periodic_market_data_refresh()),
            asyncio.create_task(_periodic_research_refresh()),
        ]
        if settings.has_newsletter_inbox:
            tasks.append(asyncio.create_task(_periodic_newsletter_poll()))
            logger.info("Newsletter inbox polling enabled: every %d min", settings.newsletter_poll_interval_minutes)
        logger.info("Auto-ingest enabled: periodic podcast/Reddit/X polling + market data + daily research refresh started")
    else:
        logger.info("Auto-ingest disabled (ENABLE_AUTO_INGEST not set); use on-demand endpoints")
    yield
    for t in tasks:
        t.cancel()
    await engine.dispose()


app = FastAPI(
    title="Murmur API",
    description="Financial media intelligence — trending stocks, themes, and investment narratives",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ingest.router, prefix="/api")
app.include_router(stocks.router, prefix="/api")
app.include_router(themes.router, prefix="/api")
app.include_router(sources.router, prefix="/api")
app.include_router(sec.router, prefix="/api")
app.include_router(watchlist.router, prefix="/api")
app.include_router(podcasts.router, prefix="/api")
app.include_router(reddit.router, prefix="/api")
app.include_router(x.router, prefix="/api")
app.include_router(research.router, prefix="/api")
app.include_router(insiders.router, prefix="/api")
app.include_router(alerts.router, prefix="/api")
app.include_router(stories.router, prefix="/api")
app.include_router(summary.router, prefix="/api")
app.include_router(newsletters.router, prefix="/api")
app.include_router(early_access.router, prefix="/api")


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}


@app.get("/api/dashboard/stats")
async def dashboard_stats():
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.database import AsyncSessionLocal
    from app.models.models import Source, Stock, Theme, StockMomentum, ThemeMomentum
    from sqlalchemy import select, func, desc

    async with AsyncSessionLocal() as db:
        total_sources = (await db.execute(select(func.count()).select_from(Source))).scalar()
        processing = (
            await db.execute(
                select(func.count()).select_from(Source).where(Source.status == "processing")
            )
        ).scalar()
        total_stocks = (await db.execute(select(func.count()).select_from(Stock))).scalar()
        total_themes = (await db.execute(select(func.count()).select_from(Theme))).scalar()

        top_stock_row = (
            await db.execute(
                select(Stock.ticker)
                .join(StockMomentum, Stock.id == StockMomentum.stock_id)
                .order_by(desc(StockMomentum.score))
                .limit(1)
            )
        ).scalar_one_or_none()

        top_theme_row = (
            await db.execute(
                select(Theme.name)
                .join(ThemeMomentum, Theme.id == ThemeMomentum.theme_id)
                .order_by(desc(ThemeMomentum.score))
                .limit(1)
            )
        ).scalar_one_or_none()

    return {
        "total_sources": total_sources,
        "sources_processing": processing,
        "total_stocks_tracked": total_stocks,
        "total_themes_tracked": total_themes,
        "top_stock": top_stock_row,
        "top_theme": top_theme_row,
    }
