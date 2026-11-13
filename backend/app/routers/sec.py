from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.sp500 import get_sp500_constituents
from app.database import get_db
from app.models.models import Source
from app.schemas.schemas import FilingFeedItem, FilingFeedResponse
from app.tasks.sec_scan import scan_ticker, scan_all_sp500, retry_failed_sec_filings, BACKFILL_SINCE

router = APIRouter(prefix="/sec", tags=["sec"])

# Quarterly and annual reports. 8-Ks are event notices with no period financials,
# so they stay on the per-stock page rather than in this feed.
PERIODIC_FORMS = ("10-Q", "10-K")


@router.get("/filings", response_model=FilingFeedResponse)
async def list_filings(
    form: Optional[str] = Query(None, description="10-Q or 10-K; omit for both"),
    ticker: Optional[str] = Query(None),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Every company's 10-Q and 10-K filings, newest by filing date. Only processed
    filings are listed, since an unprocessed one has no summary or metrics to show."""
    if form is not None and form not in PERIODIC_FORMS:
        raise HTTPException(status_code=400, detail=f"form must be one of {', '.join(PERIODIC_FORMS)}")

    base = select(Source).where(Source.type.in_(PERIODIC_FORMS), Source.status == "completed")
    if ticker:
        base = base.where(Source.source_metadata["ticker"].astext == ticker.strip().upper())

    matched = base.subquery()
    count_rows = (
        await db.execute(select(matched.c.type, func.count()).group_by(matched.c.type))
    ).all()
    counts = {f: 0 for f in PERIODIC_FORMS}
    counts.update({t: n for t, n in count_rows})

    q = base.where(Source.type == form) if form else base
    rows = (
        await db.execute(
            q.order_by(desc(func.coalesce(Source.published_at, Source.created_at)), desc(Source.id))
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    return FilingFeedResponse(
        filings=[
            FilingFeedItem.from_source(
                s,
                ticker=(s.source_metadata or {}).get("ticker"),
                company=s.channel,
            )
            for s in rows
        ],
        total=counts[form] if form else sum(counts.values()),
        counts=counts,
    )


@router.get("/sp500")
async def list_sp500():
    """Tracked S&P 500 tickers available for SEC filing ingestion."""
    companies = get_sp500_constituents()
    return {"companies": companies, "total": len(companies)}


@router.post("/scan/{ticker}")
async def scan_one_ticker(ticker: str, since: Optional[str] = Query(None)):
    """Fetch and ingest 10-K/10-Q/8-K-earnings filings for one S&P 500 ticker.
    Defaults to the last 10 days; pass ?since=YYYY-MM-DD for a wider range."""
    try:
        created_ids = await scan_ticker(ticker.upper(), since_date=since)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return {
        "ticker": ticker.upper(),
        "new_sources": created_ids,
        "count": len(created_ids),
    }


@router.post("/scan")
async def scan_full_sp500(background_tasks: BackgroundTasks, since: Optional[str] = Query(None)):
    """Kick off a full S&P 500 scan in the background. This can take a long time
    (hundreds of companies, each requiring SEC + OpenAI calls) so it runs async
    and does not block the response. Defaults to the last 10 days."""
    background_tasks.add_task(scan_all_sp500, since)
    return {"status": "started", "detail": "Full S&P 500 scan running in the background"}


@router.post("/backfill")
async def backfill_sp500(background_tasks: BackgroundTasks):
    """One-time historical catch-up: ingest every 10-K/10-Q/8-K-earnings filing for
    all S&P 500 companies since {BACKFILL_SINCE}. Runs in the background; expect this
    to take roughly an hour and to make a meaningful number of OpenAI API calls."""
    background_tasks.add_task(scan_all_sp500, BACKFILL_SINCE)
    return {
        "status": "started",
        "detail": f"Full S&P 500 backfill since {BACKFILL_SINCE} running in the background",
    }


@router.post("/retry-failed")
async def retry_failed(background_tasks: BackgroundTasks):
    """Re-process SEC filing sources currently marked 'failed' (mainly rate-limit
    failures from before retry-with-backoff was added)."""
    background_tasks.add_task(retry_failed_sec_filings)
    return {"status": "started", "detail": "Retrying failed SEC filings in the background"}
