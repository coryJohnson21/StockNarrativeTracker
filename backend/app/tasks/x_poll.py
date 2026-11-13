import asyncio
import logging
from datetime import date, datetime

from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.models import Source, XFeed
from app.services.ingestion_pause import is_paused
from app.services.market_calendar import is_trading_day
from app.services.x import XNotConfigured, search_posts
from app.services.x_digest import generate_digest
from app.tasks.processing import process_text_source

logger = logging.getLogger(__name__)

# One Source per post means a sweep can queue hundreds of extraction calls, where
# the Reddit poller this was modeled on queues a handful. Serializing them made a
# full backfill take minutes; 4 at a time keeps the OpenAI call rate civil while
# finishing a poll promptly.
_processing_semaphore = asyncio.Semaphore(4)

# Pause between feeds so a sweep of many feeds arrives as a trickle rather than a
# burst. X's per-endpoint window is far tighter than the monthly post cap.
_INTER_FEED_DELAY = 2.0

# One Source per post. Batching posts into a digest was tried first and lost most of
# the signal: the extractor is built to read one piece of content with one narrative
# and emit one mention per stock, so 25 unrelated tweets came back summarized into a
# handful of mentions (sometimes zero). Per-post sources mean the mention count is a
# real count of posts, and every mention carries that post's own context and
# sentiment instead of a blended average.
#
# This costs one extraction call per post rather than per batch. X mentions are
# already discounted in scoring (REDDIT/X channel weighting in services/momentum.py),
# so a chatty account gaining share-of-voice by volume is damped there, not here.
MAX_POSTS_PER_POLL = 50


async def _process_bounded(source_id: str, text: str) -> None:
    async with _processing_semaphore:
        await process_text_source(source_id, text)


def channel_label(feed: XFeed) -> str:
    """Sources ingested from an X feed are stamped with this channel, which is also
    the key reliability scoring groups by (services/reliability.py)."""
    return feed.label


async def poll_x_feed(feed_id) -> list[str]:
    """Fetch posts newer than the last one seen, create one Source per post, run each
    through the text extraction pipeline, and stamp last_polled_at/last_post_id."""
    async with AsyncSessionLocal() as db:
        feed = (await db.execute(select(XFeed).where(XFeed.id == feed_id))).scalar_one_or_none()
        if feed is None:
            raise ValueError("X feed not found")

        posts = await search_posts(
            feed.kind, feed.value, since_id=feed.last_post_id, max_results=settings.x_max_results
        )

        created: list[tuple[str, str]] = []
        if posts:
            # Newest first from X; insert oldest-first so published_at order matches
            # the order rows were created.
            ordered = list(reversed(posts))[:MAX_POSTS_PER_POLL]
            newest = max(int(p["id"]) for p in posts)
            label = channel_label(feed)

            for post in ordered:
                # X returns the same post to two feeds when both match it (an account
                # feed and a search feed, say). The URL is the natural key.
                existing = await db.execute(select(Source).where(Source.url == post["url"]))
                if existing.scalar_one_or_none() is not None:
                    continue

                source = Source(
                    type="x",
                    url=post["url"],
                    # The post's own first line, so the list reads like a feed rather
                    # than a row of identical "N posts" titles.
                    title=post["title"],
                    channel=label,
                    status="pending",
                    source_metadata={
                        "x_feed_id": str(feed.id),
                        "x_post_id": post["id"],
                        "x_handle": post["handle"],
                        "x_like_count": post.get("like_count"),
                        "x_repost_count": post.get("repost_count"),
                        "x_view_count": post.get("view_count"),
                    },
                )
                # X gives a real publish time, unlike a pasted transcript; momentum
                # windows key off published_at, so pass it through when parseable.
                if post.get("created_at"):
                    try:
                        source.published_at = datetime.fromisoformat(
                            post["created_at"].replace("Z", "+00:00")
                        ).replace(tzinfo=None)
                    except ValueError:
                        logger.warning("Unparseable X created_at: %r", post["created_at"])

                db.add(source)
                await db.commit()
                await db.refresh(source)
                created.append((str(source.id), post["text"]))

            # Advance the cursor only for posts actually committed above. If this
            # function raises partway through, the next poll re-fetches from the old
            # cursor rather than skipping the posts it never stored. (Re-fetching
            # costs a read; silently losing posts costs the signal.)
            feed.last_post_id = str(newest)

        feed.last_polled_at = datetime.utcnow()
        await db.commit()

    await asyncio.gather(*(_process_bounded(sid, text) for sid, text in created))
    return [sid for sid, _ in created]


async def poll_all_x_feeds() -> dict:
    if not settings.has_x:
        logger.info("X poll skipped: no X_BEARER_TOKEN configured")
        return {"new_posts": 0, "failed_feeds": [], "skipped": "not_configured"}

    async with AsyncSessionLocal() as db:
        if await is_paused(db, "x"):
            logger.info("X poll skipped: ingestion paused")
            return {"new_posts": 0, "failed_feeds": [], "skipped": "paused"}
        feed_ids = [row[0] for row in (await db.execute(select(XFeed.id))).all()]

    total_new = 0
    failed = []
    for i, feed_id in enumerate(feed_ids):
        if i:
            await asyncio.sleep(_INTER_FEED_DELAY)
        try:
            total_new += len(await poll_x_feed(feed_id))
        except XNotConfigured:
            logger.info("X poll aborted: token removed mid-run")
            break
        except Exception:
            logger.exception(f"X poll failed for feed {feed_id}")
            failed.append(str(feed_id))

    logger.info(f"X poll complete: {total_new} new posts ingested, {len(failed)} feeds failed")

    # Refresh today's recap so the page reflects what just landed. Only on trading
    # days, and only when something new arrived -- rewriting an unchanged day would
    # spend an OpenAI call to produce the same text.
    if total_new:
        today = date.today()
        if is_trading_day(today):
            try:
                async with AsyncSessionLocal() as db:
                    await generate_digest(db, today, force=True)
            except Exception:
                logger.exception("X digest refresh failed for %s", today)

    return {"new_posts": total_new, "failed_feeds": failed}
