from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services.stories import get_story_feed

router = APIRouter(prefix="/stories", tags=["stories"])


@router.get("/feed")
async def get_story_feed_endpoint(
    days: int = Query(3, ge=1, le=30),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """The top stories across all stocks with coverage in the last `days`, most
    important first. Each has its headline, up to two takeaways, the sources behind
    it, how widely and quickly it spread (`channel_count` outlets in `spread_hours`),
    the stock's move since it broke (`price.since_excess_pct` is net of SPY) and its
    novelty (0-1). `spread_hours`, `novelty` and `price` are null when unmeasured."""
    return await get_story_feed(db, days=days, limit=limit)
