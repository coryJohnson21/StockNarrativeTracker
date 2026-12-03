"""Group already-ingested mentions into stories (new sources are grouped as they
are processed). Stories are only useful while they're recent, so this covers a
window rather than all history.

Run it detached -- a dev-server reload would kill it mid-way if run through an
endpoint:

    docker compose exec -d backend python -m app.tasks.backfill_stories --days 30

Mentions are assigned oldest first within each stock, stocks in parallel. Every
mention that doesn't clear the embedding threshold costs one small-model call
(gpt-4o-mini, a fraction of a cent). Stories that crossed the spread threshold in
the last --alert-days days get their notifications raised, dated when they crossed.
"""
import argparse
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select, update, delete, exists

from app.database import AsyncSessionLocal
from app.models.models import AlertEvent, Stock, StockMention, Story
from app.services.alerts import evaluate_story_alerts
from app.services.stories import assign_mentions

logger = logging.getLogger(__name__)


async def backfill_stories(
    days: int = 30,
    alert_days: int = 7,
    reset: bool = False,
    concurrency: int = 6,
    use_model: bool = True,
    tickers: Optional[list[str]] = None,
) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        if reset:
            scope = [StockMention.mentioned_at >= since]
            if tickers:
                scope.append(StockMention.stock_id.in_(select(Stock.id).where(Stock.ticker.in_([t.upper() for t in tickers]))))
            affected = [
                sid
                for (sid,) in (
                    await db.execute(select(StockMention.story_id).where(*scope, StockMention.story_id.isnot(None)).distinct())
                ).all()
            ]
            await db.execute(update(StockMention).where(*scope).values(story_id=None))
            if affected:
                await db.execute(delete(AlertEvent).where(AlertEvent.kind == "story", AlertEvent.story_id.in_(affected)))
                await db.execute(
                    delete(Story).where(Story.id.in_(affected), ~exists().where(StockMention.story_id == Story.id))
                )
            await db.commit()
        query = select(StockMention.stock_id).where(
            StockMention.mentioned_at >= since,
            StockMention.embedding.isnot(None),
            StockMention.story_id.is_(None),
        )
        if tickers:
            query = query.join(Stock, StockMention.stock_id == Stock.id).where(Stock.ticker.in_([t.upper() for t in tickers]))
        stock_ids = [sid for (sid,) in (await db.execute(query.distinct())).all()]

    logger.info("Backfilling stories for %d stocks since %s", len(stock_ids), since.date())
    sem = asyncio.Semaphore(concurrency)
    touched: set = set()
    failed = 0
    done = 0

    async def run(stock_id) -> None:
        nonlocal failed, done
        async with sem:
            try:
                async with AsyncSessionLocal() as db:
                    ids = [
                        mid
                        for (mid,) in (
                            await db.execute(
                                select(StockMention.id).where(
                                    StockMention.stock_id == stock_id,
                                    StockMention.mentioned_at >= since,
                                    StockMention.embedding.isnot(None),
                                    StockMention.story_id.is_(None),
                                )
                            )
                        ).all()
                    ]
                    touched.update(await assign_mentions(db, ids, use_model=use_model))
            except Exception:
                failed += 1
                logger.exception("Story backfill failed for stock %s", stock_id)
            done += 1
            if done % 50 == 0:
                logger.info("Story backfill: %d/%d stocks", done, len(stock_ids))

    await asyncio.gather(*(run(s) for s in stock_ids))

    async with AsyncSessionLocal() as db:
        raised = await evaluate_story_alerts(db, touched, fresh_hours=alert_days * 24)

    result = {"stocks": len(stock_ids), "stories_touched": len(touched), "failed_stocks": failed, "story_alerts": raised}
    logger.info("Story backfill done: %s", result)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--alert-days", type=int, default=7)
    parser.add_argument("--reset", action="store_true", help="clear story assignments in the window first")
    parser.add_argument("--no-model", action="store_true", help="embedding matches only; no model calls")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--ticker", action="append", help="limit to this ticker (repeatable)")
    args = parser.parse_args()
    print(
        asyncio.run(
            backfill_stories(
                days=args.days,
                alert_days=args.alert_days,
                reset=args.reset,
                concurrency=args.concurrency,
                use_model=not args.no_model,
                tickers=args.ticker,
            )
        )
    )
