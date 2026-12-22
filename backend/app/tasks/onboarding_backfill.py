"""First backfill after onboarding, so the feed is not empty, with progress to poll.

Progress lives in memory: it only matters for the few minutes someone is watching the
setup screen. A restart loses it (the endpoint then 404s) and also kills the backfill
itself; see "Reloads kill background jobs" in the README for recovering sources.
"""
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from app.data.sp500 import find_company
from app.tasks.podcast_poll import poll_feed
from app.tasks.sec_scan import recent_window_since, scan_ticker

logger = logging.getLogger(__name__)

# One quarter, so each company has at least its latest 10-Q or 10-K.
FILING_LOOKBACK_DAYS = 90
# Wide enough to catch weekly and fortnightly shows; the cap is what bounds the
# transcription spend on a daily one.
FEED_LOOKBACK_DAYS = 14
FEED_MAX_EPISODES = 2

_MAX_JOBS = 20


@dataclass
class BackfillJob:
    id: str
    steps_total: int
    steps_done: int = 0
    status: str = "running"  # running | completed
    current_step: str | None = None
    sources_created: int = 0
    failed_steps: list[str] = field(default_factory=list)


_jobs: dict[str, BackfillJob] = {}


def filing_tickers(tickers: list[str]) -> list[str]:
    """The tickers the SEC scanner can handle: it only knows S&P 500 companies."""
    return [t for t in tickers if find_company(t) is not None]


def create_job(steps_total: int) -> BackfillJob:
    job = BackfillJob(id=str(uuid.uuid4()), steps_total=steps_total)
    _jobs[job.id] = job
    while len(_jobs) > _MAX_JOBS:
        del _jobs[next(iter(_jobs))]
    return job


def get_job(job_id: str) -> BackfillJob | None:
    return _jobs.get(job_id)


async def run_backfill(job: BackfillJob, tickers: list[str], feeds: list[tuple[str, str]]) -> None:
    """Ingest recent filings for `tickers`, then recent episodes for `feeds`
    (id, label). Filings go first because they need no transcription, so they are
    the quickest way to put something on screen. One step failing does not stop the rest."""

    async def step(name: str, work: Callable[[], Awaitable[list[str]]]) -> None:
        job.current_step = name
        try:
            job.sources_created += len(await work())
        except Exception:
            logger.exception("Onboarding backfill step failed: %s", name)
            job.failed_steps.append(name)
        job.steps_done += 1

    filings_since = recent_window_since(FILING_LOOKBACK_DAYS)
    for ticker in tickers:
        await step(f"{ticker} filings", lambda: scan_ticker(ticker, filings_since))

    episodes_since = datetime.utcnow() - timedelta(days=FEED_LOOKBACK_DAYS)
    for feed_id, label in feeds:
        await step(label, lambda: poll_feed(feed_id, since=episodes_since, max_new=FEED_MAX_EPISODES))

    job.current_step = None
    job.status = "completed"
    logger.info(
        "Onboarding backfill %s done: %d sources, %d of %d steps failed",
        job.id, job.sources_created, len(job.failed_steps), job.steps_total,
    )
