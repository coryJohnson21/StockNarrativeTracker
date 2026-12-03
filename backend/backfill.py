"""Re-fetch full text for already-created X sources and run extraction.

The sources were committed by a run that crashed before processing, so their text
was never stored. Re-reading the same posts within 24h is deduped by X (free).
"""
import asyncio
from sqlalchemy import select
from app.database import AsyncSessionLocal
from app.models.models import Source, XFeed
from app.services.x import search_posts
from app.tasks.processing import process_text_source

LIMIT = None  # None = all

async def main():
    async with AsyncSessionLocal() as db:
        feeds = (await db.execute(select(XFeed))).scalars().all()
        pend = (await db.execute(
            select(Source).where(Source.type == 'x', Source.status == 'pending')
        )).scalars().all()
    by_url = {s.url: s for s in pend}
    print(f"{len(by_url)} pending sources")

    texts = {}
    for f in feeds:
        try:
            for p in await search_posts(f.kind, f.value, max_results=50):
                if p["url"] in by_url:
                    texts[p["url"]] = p["text"]
        except Exception as e:
            print(f"  fetch failed {f.label}: {e}")
        await asyncio.sleep(2)
    print(f"recovered text for {len(texts)} / {len(by_url)}")

    todo = [(str(by_url[u].id), t) for u, t in texts.items()]
    if LIMIT:
        todo = todo[:LIMIT]
    print(f"processing {len(todo)}...")
    done = 0
    for sid, text in todo:
        try:
            await process_text_source(sid, text)
        except Exception as e:
            print("  proc fail", sid, e)
        done += 1
        if done % 50 == 0:
            print(f"  {done}/{len(todo)}")
    print("done", done)

asyncio.run(main())
