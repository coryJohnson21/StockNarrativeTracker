"""Reprocess only the posts that name a company but produced no mention.

Text is already stored in transcripts, so this needs no X reads.
"""
import asyncio
from sqlalchemy import select, text as sqltext
from app.database import AsyncSessionLocal
from app.tasks.processing import process_text_source

Q = """
SELECT s.id, t.content
FROM sources s JOIN transcripts t ON t.source_id = s.id
WHERE s.type='x' AND s.status='completed'
  AND NOT EXISTS (SELECT 1 FROM stock_mentions WHERE source_id=s.id)
  AND t.content ~* '(Verizon|Apple|Tesla|Nvidia|Microsoft|Amazon|Google|Alphabet|Meta|Netflix|Palantir|Broadcom|Oracle|Intel|Micron|Boeing|Starbucks|Chipotle|Walmart|Costco|Disney|Coinbase|Robinhood|Webull|AMD|Salesforce|Uber|Ford|Pfizer)'
"""

async def main():
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(sqltext(Q))).all()
    print(f"reprocessing {len(rows)} posts")
    for sid, content in rows:
        try:
            await process_text_source(str(sid), content)
        except Exception as e:
            print("  fail", sid, e)
    print("done")

asyncio.run(main())
