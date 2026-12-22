"""Send the morning brief each weekday at MORNING_BRIEF_TIME.

Preview what would go out now, without sending anything:

    docker compose exec backend python -m app.tasks.morning_brief

Add --send to email it, which is also how to check the provider settings."""
import argparse
import asyncio
import logging
from datetime import datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from app.config import settings
from app.database import AsyncSessionLocal
from app.services.digest import Brief, build_brief
from app.services.email import missing_settings, send_email

logger = logging.getLogger(__name__)

# The schedule re-reads the clock this often instead of sleeping until the target:
# a laptop that sleeps overnight pauses the timer but not the clock.
CLOCK_CHECK_SECONDS = 60
SEND_ATTEMPTS = 3
SEND_RETRY_SECONDS = 60


def parse_send_time(raw: str) -> time:
    return datetime.strptime(raw.strip(), "%H:%M").time()


def next_send(after: datetime, at: time) -> datetime:
    """The first weekday `at` strictly after the aware datetime `after`, in its zone."""
    day = after.date()
    while True:
        target = datetime.combine(day, at, tzinfo=after.tzinfo)
        if target > after and day.weekday() < 5:
            return target
        day += timedelta(days=1)


def previous_send(before: datetime, at: time) -> datetime:
    """The last weekday `at` strictly before `before`: where the previous brief ended,
    so Monday's covers the weekend."""
    day = before.date()
    while True:
        target = datetime.combine(day, at, tzinfo=before.tzinfo)
        if target < before and day.weekday() < 5:
            return target
        day -= timedelta(days=1)


def _naive_utc(at: datetime) -> datetime:
    """Database timestamps are UTC without a zone."""
    return at.astimezone(timezone.utc).replace(tzinfo=None)


async def compose_brief(until: datetime, at: time) -> Optional[Brief]:
    async with AsyncSessionLocal() as db:
        return await build_brief(db, until.date(), _naive_utc(previous_send(until, at)), _naive_utc(until))


async def _send_with_retry(brief: Brief, idempotency_key: Optional[str]) -> None:
    for attempt in range(1, SEND_ATTEMPTS + 1):
        try:
            await send_email(brief.subject, brief.html, brief.text, idempotency_key)
            return
        except Exception:
            if attempt == SEND_ATTEMPTS:
                raise
            logger.warning("Morning brief send attempt %d failed; retrying", attempt, exc_info=True)
            await asyncio.sleep(SEND_RETRY_SECONDS)


async def run_morning_brief(until: datetime, at: time) -> dict:
    """Build and email the brief for the window ending at `until`. Sends nothing when
    nothing is notable."""
    brief = await compose_brief(until, at)
    if brief is None:
        logger.info("Morning brief for %s skipped: nothing notable", until.date())
        return {"sent": False, "cards": 0}
    await _send_with_retry(brief, f"murmur-morning-brief-{until.date().isoformat()}")
    logger.info("Morning brief for %s sent with %d cards", until.date(), len(brief.cards))
    return {"sent": True, "cards": len(brief.cards)}


async def run_schedule() -> None:
    """Loop forever, sending one brief per weekday. The first target is always in the
    future, so a restart after this morning's brief doesn't send it again."""
    missing = missing_settings()
    if missing:
        logger.error("Morning brief is enabled but email is not configured; set %s", ", ".join(missing))
        return
    try:
        at = parse_send_time(settings.morning_brief_time)
        zone = ZoneInfo(settings.morning_brief_timezone)
    except (ValueError, KeyError):
        logger.exception("Morning brief is off: bad MORNING_BRIEF_TIME or MORNING_BRIEF_TIMEZONE")
        return

    while True:
        target = next_send(datetime.now(zone), at)
        logger.info("Next morning brief: %s", target.isoformat())
        while (wait := (target - datetime.now(timezone.utc)).total_seconds()) > 0:
            await asyncio.sleep(min(wait, CLOCK_CHECK_SECONDS))
        try:
            await run_morning_brief(target, at)
        except Exception:
            logger.exception("Morning brief for %s failed", target.date())


async def _main(send: bool) -> None:
    at = parse_send_time(settings.morning_brief_time)
    brief = await compose_brief(datetime.now(ZoneInfo(settings.morning_brief_timezone)), at)
    if brief is None:
        print("Nothing notable since the last brief; no email would be sent.")
        return
    print(f"Subject: {brief.subject}\n\n{brief.text}")
    if send:
        # No idempotency key: a manual test mustn't use up the scheduled send's.
        await send_email(brief.subject, brief.html, brief.text)
        print("Sent.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Preview the morning brief, or email it now with --send.")
    parser.add_argument("--send", action="store_true", help="email it to EMAIL_TO as well as printing it")
    asyncio.run(_main(parser.parse_args().send))
