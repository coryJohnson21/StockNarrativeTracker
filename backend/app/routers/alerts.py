from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services.alerts import evaluate_signal_alerts, list_alerts, mark_read, unread_counts

router = APIRouter(prefix="/alerts", tags=["alerts"])

Scope = Literal["all", "watchlist"]
Kind = Literal["story", "signal", "label"]


@router.get("")
async def get_alerts(
    scope: Scope = "all",
    kind: Optional[Kind] = None,
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    before: Optional[datetime] = None,
    db: AsyncSession = Depends(get_db),
):
    """Notifications, newest first. Page with `before` = the last item's event_at."""
    return await list_alerts(db, scope=scope, kind=kind, unread_only=unread_only, limit=limit, before=before)


@router.get("/unread-count")
async def get_unread_count(db: AsyncSession = Depends(get_db)):
    return await unread_counts(db)


@router.post("/{alert_id}/read")
async def read_one(alert_id: UUID, db: AsyncSession = Depends(get_db)):
    if await mark_read(db, [alert_id]) == 0:
        raise HTTPException(404, "No unread alert with that id")
    return await unread_counts(db)


@router.post("/read-all")
async def read_all(scope: Scope = "all", db: AsyncSession = Depends(get_db)):
    marked = await mark_read(db, scope=scope)
    return {"marked": marked, **(await unread_counts(db))}


@router.post("/evaluate")
async def evaluate(db: AsyncSession = Depends(get_db)):
    """Run the divergence detectors for every watchlist name now, rather than
    waiting for the next source, insider scan or research refresh."""
    return {"signal_alerts": await evaluate_signal_alerts(db)}
