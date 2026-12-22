from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.data.starter_feeds import GENERAL_FEEDS, STARTER_SECTORS
from app.database import get_db
from app.schemas.schemas import (
    OnboardingBackfillResponse,
    OnboardingOptionsResponse,
    OnboardingRequest,
    OnboardingResponse,
)
from app.services.onboarding import apply_plan, build_plan
from app.tasks.onboarding_backfill import BackfillJob, create_job, filing_tickers, get_job, run_backfill

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _job_response(job: BackfillJob) -> OnboardingBackfillResponse:
    return OnboardingBackfillResponse(
        job_id=job.id,
        status=job.status,
        steps_total=job.steps_total,
        steps_done=job.steps_done,
        current_step=job.current_step,
        sources_created=job.sources_created,
        failed_steps=job.failed_steps,
    )


@router.get("/options", response_model=OnboardingOptionsResponse)
async def onboarding_options():
    """The sectors to choose from, with the tickers and shows each one brings."""
    return {
        "sectors": [{"name": name, **starter} for name, starter in STARTER_SECTORS.items()],
        "general_feeds": GENERAL_FEEDS,
    }


@router.post("", response_model=OnboardingResponse, status_code=201)
async def start_onboarding(
    request: OnboardingRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Set up a starter feed: put the picks on the watchlist, subscribe the matching
    shows, and backfill recent filings and episodes in the background. Only newly
    added tickers and feeds are backfilled, so repeating a request costs nothing."""
    try:
        plan = build_plan(request.sectors, request.tickers)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        result = await apply_plan(db, plan)
    except IntegrityError:
        # A double submit: the other request inserted the same rows first.
        await db.rollback()
        raise HTTPException(status_code=409, detail="Setup is already running for these picks")

    tickers = filing_tickers(result.tickers_added)
    feeds = [(str(f.id), f.label) for f in result.feeds_added]
    # Without an OpenAI key every ingested source would just be marked failed.
    if not settings.has_openai:
        backfill = OnboardingBackfillResponse(status="skipped", detail="No OpenAI key is configured")
    elif not tickers and not feeds:
        backfill = OnboardingBackfillResponse(status="skipped", detail="Nothing new to backfill")
    else:
        job = create_job(len(tickers) + len(feeds))
        background_tasks.add_task(run_backfill, job, tickers, feeds)
        backfill = _job_response(job)

    return OnboardingResponse(
        sectors=plan.sectors,
        tickers_added=result.tickers_added,
        tickers_existing=result.tickers_existing,
        tickers_unresolved=result.tickers_unresolved,
        feeds_added=[f.label for f in result.feeds_added],
        feeds_existing=result.feeds_existing,
        backfill=backfill,
    )


@router.get("/backfill/{job_id}", response_model=OnboardingBackfillResponse)
async def backfill_progress(job_id: str):
    """Progress of a backfill started by POST /onboarding. 404 once the server has
    restarted, since progress is only held in memory."""
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Backfill not found")
    return _job_response(job)
