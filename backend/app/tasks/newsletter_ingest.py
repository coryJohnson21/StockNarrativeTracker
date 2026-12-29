"""Intake shared by the newsletter webhook and the Gmail poller: decide whether an
email is worth ingesting, then get or create its Source."""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.models import Source, Transcript
from app.services.newsletters import (
    MIN_NEWSLETTER_CHARS,
    InboundEmail,
    Newsletter,
    is_allowed_sender,
    parse_newsletter,
)

NEWSLETTER_SOURCE_TYPE = "newsletter"


def screen_email(email: InboundEmail) -> tuple[Optional[Newsletter], str]:
    """The cleaned newsletter, or None and the reason it is not being ingested."""
    if not is_allowed_sender(email.sender, settings.newsletter_allowed_senders):
        return None, "sender not allowed"
    newsletter = parse_newsletter(email, now=datetime.utcnow())
    if len(newsletter.body) < MIN_NEWSLETTER_CHARS:
        return None, "too little text"
    return newsletter, ""


async def store_newsletter(
    db: AsyncSession, newsletter: Newsletter, stale_after: Optional[timedelta] = None
) -> tuple[Source, bool]:
    """Get or create the Source for this issue. The flag says whether it needs
    processing: False for a repeat, unless the earlier attempt failed or, when
    `stale_after` is given, has sat unfinished that long (the server restarted)."""
    # Providers retry slow webhooks, so the same email can arrive twice at once.
    # Serialize on the content hash until this transaction commits.
    lock_key = int(newsletter.content_hash[:15], 16)
    await db.execute(select(func.pg_advisory_xact_lock(lock_key)))

    existing = (
        await db.execute(
            select(Source)
            .where(
                Source.type == NEWSLETTER_SOURCE_TYPE,
                Source.source_metadata["content_hash"].astext == newsletter.content_hash,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        now = datetime.utcnow()
        retry = existing.status == "failed" or (
            stale_after is not None
            and existing.status in ("pending", "processing")
            and existing.updated_at < now - stale_after
        )
        if retry:
            existing.status = "pending"
            existing.error_message = None
            existing.updated_at = now  # so a concurrent poll sees it as in progress
        await db.commit()
        return existing, retry

    source = Source(
        type=NEWSLETTER_SOURCE_TYPE,
        title=newsletter.title,
        channel=newsletter.channel,
        published_at=newsletter.published_at,
        status="pending",
        source_metadata={"content_hash": newsletter.content_hash},
    )
    # Keep the text from the start: if the server restarts mid-processing,
    # tasks/reprocess_stuck.py can pick it up from here.
    source.transcript = Transcript(content=newsletter.body)
    db.add(source)
    await db.commit()
    return source, True
