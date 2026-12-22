from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc
from typing import Optional

from app.database import get_db
from app.models.models import Source, Transcript, StockMention, ThemeMention, Stock, Theme
from app.schemas.schemas import SourceResponse, SourceListResponse
from app.services.momentum import scored_source_filter
from app.services.speakers import speaker_payload
from sqlalchemy.orm import selectinload

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=SourceListResponse)
async def list_sources(
    status: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    # Excluded channels (Reddit) are still ingested but not listed in the app.
    q = select(Source).where(scored_source_filter()).order_by(desc(Source.created_at))
    if status:
        q = q.where(Source.status == status)

    count_q = select(func.count()).select_from(Source).where(scored_source_filter())
    if status:
        count_q = count_q.where(Source.status == status)

    total_result = await db.execute(count_q)
    total = total_result.scalar()

    result = await db.execute(q.offset(offset).limit(limit))
    sources = result.scalars().all()

    return {"sources": sources, "total": total}


@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(source_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Source).where(Source.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return source


@router.get("/{source_id}/transcript")
async def get_transcript(source_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Transcript).where(Transcript.source_id == source_id)
    )
    transcript = result.scalar_one_or_none()
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not found")
    return {
        "source_id": source_id,
        "content": transcript.content,
        "language": transcript.language,
        "created_at": transcript.created_at,
    }


@router.get("/{source_id}/extractions")
async def get_source_extractions(source_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Source).where(Source.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    stock_rows = await db.execute(
        select(StockMention, Stock.ticker, Stock.company_name)
        .join(Stock, StockMention.stock_id == Stock.id)
        .where(StockMention.source_id == source_id)
        .order_by(StockMention.sentiment_score.desc())
    )
    stocks = [
        {
            "ticker": ticker,
            "company": company,
            "sentiment": round(m.sentiment_score or 0),
            "context": m.context,
            "speaker": speaker_payload(m),
        }
        for m, ticker, company in stock_rows.all()
    ]

    theme_rows = await db.execute(
        select(ThemeMention, Theme.name)
        .join(Theme, ThemeMention.theme_id == Theme.id)
        .where(ThemeMention.source_id == source_id)
        .order_by(ThemeMention.sentiment_score.desc())
    )
    themes = [
        {"name": name, "sentiment": round(m.sentiment_score or 0), "context": m.context}
        for m, name in theme_rows.all()
    ]

    metadata = source.source_metadata or {}
    return {
        "source_id": source_id,
        "summary": metadata.get("summary"),
        "calls": metadata.get("calls", []),
        "stocks": stocks,
        "themes": themes,
    }


@router.delete("/{source_id}", status_code=204)
async def delete_source(source_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Source).where(Source.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    await db.delete(source)
    await db.commit()
