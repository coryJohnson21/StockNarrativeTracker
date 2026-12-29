"""Ingest newsletters from the dedicated Gmail inbox (NEWSLETTER_EMAIL).

A message is labelled as handled only once its source has finished processing, so one
interrupted at any earlier point is picked up again by a later poll, where the
content hash stops it becoming a second source.

Check now:
    docker compose exec backend python -m app.tasks.newsletter_poll
"""
import asyncio
import logging
import sys
from collections import Counter
from datetime import timedelta
from typing import Optional

from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.models import Source
from app.services.newsletter_inbox import (
    INGESTED_LABEL,
    SKIPPED_LABEL,
    InboxError,
    InboxMessage,
    fetch_unhandled,
    label_messages,
)
from app.services.newsletters import Newsletter, from_mime, is_google_account_mail
from app.tasks.newsletter_ingest import screen_email, store_newsletter
from app.tasks.processing import process_text_source

logger = logging.getLogger(__name__)

# Each newsletter is an extraction call; a backlog clears over successive polls.
MAX_MESSAGES_PER_POLL = 10
MAX_MESSAGE_BYTES = 10 * 1024 * 1024
# After this many failures the message is labelled skipped, so it can't hold a slot in
# every poll forever. Its source stays in the database as failed, text included.
MAX_PROCESSING_ATTEMPTS = 5
# Unfinished for this long means the process working on it died.
STALE_AFTER = timedelta(hours=1)

_failed_attempts: Counter = Counter()  # by source id; a restart just grants more tries


def _screen(raw: bytes) -> tuple[Optional[Newsletter], str]:
    email = from_mime(raw)
    # Checked here, not in screen_email: only a Gmail inbox gets mail about itself.
    if is_google_account_mail(email.sender):
        return None, "Google account email"
    return screen_email(email)


async def _process(source_id, body: str) -> bool:
    await process_text_source(str(source_id), body)  # records a failure on the source
    async with AsyncSessionLocal() as db:
        source = (await db.execute(select(Source).where(Source.id == source_id))).scalar_one_or_none()
    # Gone means it was deleted from the Sources page meanwhile: don't bring it back.
    return source is None or source.status == "completed"


async def _ingest(message: InboxMessage) -> tuple[str, Optional[str]]:
    """Outcome for the summary, and the label to apply (None = try again next poll)."""
    if message.raw is None:
        logger.warning("Skipped newsletter email %d: over the size limit", message.uid)
        return "skipped", SKIPPED_LABEL
    try:
        # Off the event loop: parsing megabytes of someone else's HTML is slow.
        newsletter, reason = await asyncio.to_thread(_screen, message.raw)
    except Exception as e:
        newsletter, reason = None, f"unreadable ({type(e).__name__})"
    if newsletter is None:
        logger.info("Skipped newsletter email %d: %s", message.uid, reason)
        return "skipped", SKIPPED_LABEL

    async with AsyncSessionLocal() as db:
        source, needs_processing = await store_newsletter(db, newsletter, stale_after=STALE_AFTER)
    if not needs_processing:
        if source.status == "completed":
            return "duplicates", INGESTED_LABEL
        return "in_progress", None

    if await _process(source.id, newsletter.body):
        _failed_attempts.pop(source.id, None)
        return "ingested", INGESTED_LABEL
    _failed_attempts[source.id] += 1
    if _failed_attempts[source.id] < MAX_PROCESSING_ATTEMPTS:
        return "failed", None
    del _failed_attempts[source.id]
    logger.warning("Giving up on newsletter email %d: source %s keeps failing", message.uid, source.id)
    return "failed", SKIPPED_LABEL


async def poll_newsletters() -> dict:
    """Raises InboxError when Gmail can't be reached or refuses the sign-in."""
    if not settings.has_newsletter_inbox:
        return {"status": "not configured"}
    if not settings.has_openai:
        # Every message would fail processing and eventually be given up on.
        logger.warning("Newsletter poll skipped: no OpenAI key configured")
        return {"status": "no OpenAI key"}

    account = (settings.newsletter_email, settings.newsletter_email_password)
    batch = await asyncio.to_thread(fetch_unhandled, *account, MAX_MESSAGES_PER_POLL, MAX_MESSAGE_BYTES)
    counts = {"ingested": 0, "duplicates": 0, "skipped": 0, "in_progress": 0, "failed": 0}
    labels: dict[int, str] = {}
    for message in batch.messages:
        try:
            outcome, label = await _ingest(message)
        except Exception as e:
            # Most likely the database. Left unlabelled however often it happens,
            # since the text may not have been stored. Type only: no email content.
            logger.error("Newsletter email %d hit %s; will retry", message.uid, type(e).__name__)
            outcome, label = "failed", None
        counts[outcome] += 1
        if label:
            labels[message.uid] = label
    if labels:
        await asyncio.to_thread(label_messages, *account, batch.uidvalidity, labels)

    result = {"status": "ok", **counts, "remaining": batch.remaining}
    logger.info("Newsletter poll complete: %s", result)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        print(asyncio.run(poll_newsletters()))
    except InboxError as e:
        sys.exit(str(e))
