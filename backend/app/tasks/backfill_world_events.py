"""Look for world events in transcripts ingested before the app did so itself.

Only adds world events: stock mentions, stories and calls are left alone. Safe to
re-run; a source already checked is skipped.

    docker compose exec backend python -m app.tasks.backfill_world_events --days 60
    ... --dry-run    list the transcripts, call nothing
"""
import argparse
import asyncio
from datetime import datetime, timedelta

from sqlalchemy import or_, select

from app.database import AsyncSessionLocal
from app.models.models import Source, Transcript
from app.services.momentum import refresh_theme_momentum
from app.services.world_events import find_world_events, store_world_events

# Worth paying a model to read: about one media transcript in six.
KEYWORDS = r"\m(geopolit|airstrike|air strike|missile|invasion|ceasefire|sanctions)"


async def main(days: int, dry_run: bool) -> None:
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Source, Transcript.content)
                .join(Transcript, Transcript.source_id == Source.id)
                .where(
                    Source.type.in_(("youtube", "podcast", "news", "x")),
                    Source.created_at > datetime.utcnow() - timedelta(days=days),
                    Transcript.content.op("~*")(KEYWORDS),
                    or_(Source.source_metadata.is_(None), ~Source.source_metadata.has_key("world_events")),
                )
                .order_by(Source.published_at)
            )
        ).all()
        print(f"{len(rows)} transcripts to check")
        if dry_run:
            return
        limit = asyncio.Semaphore(4)

        async def find(source, content):
            async with limit:
                try:
                    return await find_world_events(source, content)
                except Exception as e:
                    print(f"  failed, left for a re-run: {source.title} ({type(e).__name__})")
                    return None

        found = await asyncio.gather(*(find(s, c) for s, c in rows))
        for (source, _), events in zip(rows, found):
            if events is None:
                continue
            await store_world_events(db, source, events)
            await db.commit()
            print(f"{source.published_at:%Y-%m-%d} {source.channel}: " + ("; ".join(e["name"] for e in events) or "-"))
        await refresh_theme_momentum(db)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=60)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    asyncio.run(main(a.days, a.dry_run))
