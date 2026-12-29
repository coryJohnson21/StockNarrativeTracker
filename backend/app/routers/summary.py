from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services.daily_summary import get_daily_summary

router = APIRouter(prefix="/summary", tags=["summary"])


@router.get("/daily")
async def get_daily_summary_endpoint(db: AsyncSession = Depends(get_db)):
    """Market conditions, the biggest stories and upcoming events. Rebuilt every two
    hours on demand. `headline` falls back to a plain one; `overview` and `macro` are null when they couldn't be written."""
    return await get_daily_summary(db)
