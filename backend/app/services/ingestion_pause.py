"""Read and write the per-platform ingestion pause (models.IngestionSetting)."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import IngestionSetting

PLATFORMS = ("reddit", "x")


async def is_paused(db: AsyncSession, platform: str) -> bool:
    row = (
        await db.execute(select(IngestionSetting).where(IngestionSetting.platform == platform))
    ).scalar_one_or_none()
    return bool(row and row.paused)


async def set_paused(db: AsyncSession, platform: str, paused: bool) -> bool:
    if platform not in PLATFORMS:
        raise ValueError(f"Unknown platform: {platform}")
    row = (
        await db.execute(select(IngestionSetting).where(IngestionSetting.platform == platform))
    ).scalar_one_or_none()
    if row is None:
        row = IngestionSetting(platform=platform)
        db.add(row)
    row.paused = paused
    row.updated_at = datetime.utcnow()
    await db.commit()
    return paused
