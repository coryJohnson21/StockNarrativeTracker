"""Find podcast episodes where a watchlist company's executive is a guest, on any show
in Apple's directory, and ingest them as one-off sources."""
import asyncio
import logging
from datetime import datetime, timedelta

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.models import CompanyExecutive, PodcastFeed, Source, Stock, WatchlistItem
from app.services import podcast as podcast_service
from app.services.executives import features_executive, refresh_executives, search_term
from app.tasks.podcast_poll import _process_bounded
from app.tasks.processing import _MAX_PODCAST_DURATION_SECONDS

logger = logging.getLogger(__name__)

EXECUTIVE_APPEARANCE_TAG = "executive appearance"

# Every ingested episode is a paid transcription. Matches over the cap are picked up by
# the next scan, since the lookback spans many scans.
MAX_NEW_EPISODES_PER_SCAN = 3
LOOKBACK = timedelta(days=14)
# Shorter than this is a news brief, not an interview.
MIN_DURATION_SECONDS = 10 * 60

# Apple allows roughly 20 searches a minute. The least recently searched executives go
# first, so a watchlist too big for one scan is covered over several.
SEARCH_DELAY_SECONDS = 3.5
MAX_SEARCHES_PER_SCAN = 100
OFFICER_LOOKUP_DELAY_SECONDS = 0.5

_scan_lock = asyncio.Lock()


def _is_candidate(episode: dict, now: datetime) -> bool:
    duration = episode["duration_seconds"]
    return now - LOOKBACK <= episode["published_at"] <= now + timedelta(days=1) and (
        duration is None or MIN_DURATION_SECONDS <= duration <= _MAX_PODCAST_DURATION_SECONDS
    )


async def _find_existing(db: AsyncSession, episode: dict) -> Source | None:
    """The same episode already ingested. Shows' audio URLs vary by tracking prefix, so
    the same title published around the same time counts too."""
    day = timedelta(days=1)
    same_release = (func.lower(Source.title) == episode["title"].lower()) & Source.published_at.between(
        episode["published_at"] - day, episode["published_at"] + day
    )
    return (
        await db.execute(select(Source).where(or_(Source.url == episode["url"], same_release)).limit(1))
    ).scalars().first()


def _tagged(metadata: dict | None, executive: CompanyExecutive, stock: Stock) -> dict:
    # Nested on purpose: a top-level "ticker" marks a company's own filing, and would
    # discount the executive's remarks as self-mentions.
    metadata = metadata or {}
    return {
        **metadata,
        "tags": [*metadata.get("tags", []), EXECUTIVE_APPEARANCE_TAG],
        "executive_appearance": {"ticker": stock.ticker, "name": executive.name, "role": executive.role},
    }


async def _ingest(
    db: AsyncSession, episode: dict, executive: CompanyExecutive, stock: Stock, subscribed: set[str], room: bool
) -> str | None:
    """Store a matched episode and return its source id, or None if there is nothing to
    process. One that arrived through a subscription is only tagged."""
    existing = await _find_existing(db, episode)
    if existing is not None:
        # Processing rewrites the metadata, so leave a source alone until it is done.
        if existing.status == "completed" and "executive_appearance" not in (existing.source_metadata or {}):
            existing.source_metadata = _tagged(existing.source_metadata, executive, stock)
            await db.commit()
        return None
    # The feed poller will ingest a subscribed show's episode; a later scan tags it.
    if not room or episode["feed_url"] in subscribed:
        return None

    source = Source(
        type="podcast",
        url=episode["url"],
        title=episode["title"],
        channel=episode["show"],
        published_at=episode["published_at"],
        duration_seconds=episode["duration_seconds"],
        status="pending",
        source_metadata=_tagged(None, executive, stock),
    )
    db.add(source)
    await db.commit()
    return str(source.id)


async def scan_executive_appearances() -> dict:
    """Refresh the executive list for every watchlist company, search for each of them,
    and ingest new episodes they appear on."""
    if _scan_lock.locked():
        logger.info("Executive appearance scan already running; skipping")
        return {"searched": 0, "new_episodes": 0, "failed_searches": 0}
    async with _scan_lock:
        return await _scan(datetime.utcnow())


async def _scan(now: datetime) -> dict:
    created: list[str] = []
    searched = failed = 0
    async with AsyncSessionLocal() as db:
        on_watchlist = Stock.ticker.in_(select(WatchlistItem.ticker))
        stock_ids = (await db.execute(select(Stock.id).where(on_watchlist))).scalars().all()
        for stock_id in stock_ids:
            try:
                stock = (await db.execute(select(Stock).where(Stock.id == stock_id))).scalar_one()
                looked_up = await refresh_executives(db, stock, now)
            except Exception:
                logger.exception("Executive lookup failed for stock %s", stock_id)
                await db.rollback()
                looked_up = True
            if looked_up:
                await asyncio.sleep(OFFICER_LOOKUP_DELAY_SECONDS)

        subscribed = set((await db.execute(select(PodcastFeed.url))).scalars().all())
        targets = (
            await db.execute(
                select(CompanyExecutive, Stock)
                .join(Stock, Stock.id == CompanyExecutive.stock_id)
                .where(on_watchlist)
                .order_by(CompanyExecutive.last_searched_at.asc().nulls_first())
                .limit(MAX_SEARCHES_PER_SCAN)
            )
        ).all()

        for i, (executive, stock) in enumerate(targets):
            if i:
                await asyncio.sleep(SEARCH_DELAY_SECONDS)
            try:
                episodes = await podcast_service.search_episodes(search_term(executive.name, stock))
            except (httpx.HTTPError, ValueError) as e:
                failed += 1
                logger.warning("Episode search failed for %s (%s): %s", executive.name, stock.ticker, e)
                if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (403, 429):
                    logger.warning("Apple is rate limiting; ending this scan early")
                    break
                continue
            searched += 1
            executive.last_searched_at = now
            await db.commit()

            for episode in episodes:
                if _is_candidate(episode, now) and features_executive(episode, executive.name, stock):
                    room = len(created) < MAX_NEW_EPISODES_PER_SCAN
                    source_id = await _ingest(db, episode, executive, stock, subscribed, room)
                    if source_id:
                        created.append(source_id)

    for source_id in created:
        await _process_bounded(source_id, False)
    logger.info(
        "Executive appearance scan complete: %d searched, %d new episodes, %d searches failed",
        searched, len(created), failed,
    )
    return {"searched": searched, "new_episodes": len(created), "failed_searches": failed}
