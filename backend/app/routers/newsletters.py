import base64
import binascii
import logging
import secrets
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.models import Source, Transcript
from app.services.newsletters import (
    MIN_NEWSLETTER_CHARS,
    Newsletter,
    from_postmark,
    from_sendgrid,
    is_allowed_sender,
    parse_newsletter,
)
from app.tasks.processing import process_text_source

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/newsletters", tags=["newsletters"])

NEWSLETTER_SOURCE_TYPE = "newsletter"


def _presented_secret(request: Request) -> str:
    """The secret from X-Webhook-Secret, or the password of HTTP Basic auth (what a
    https://user:password@host webhook URL turns into). Deliberately not accepted as a
    query parameter, which would write it to the access log."""
    header = request.headers.get("x-webhook-secret")
    if header:
        return header
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic":
        return ""
    try:
        return base64.b64decode(encoded, validate=True).decode().partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        return ""


def verify_webhook_secret(request: Request) -> None:
    expected = settings.newsletter_webhook_secret.strip()
    if not expected:
        # Fail closed: an unauthenticated ingest endpoint spends OpenAI credit.
        raise HTTPException(status_code=503, detail="Newsletter ingestion is not configured")
    if not secrets.compare_digest(_presented_secret(request).encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


async def store_newsletter(db: AsyncSession, newsletter: Newsletter) -> tuple[Source, bool]:
    """Get or create the Source for this issue. The flag says whether it needs
    processing: False for a re-forward, unless the earlier attempt failed."""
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
        retry = existing.status == "failed"
        if retry:
            existing.status = "pending"
            existing.error_message = None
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
    # The email can't be fetched again, so keep its text from the start: if the server
    # restarts mid-processing, tasks/reprocess_stuck.py can pick it up from here.
    source.transcript = Transcript(content=newsletter.body)
    db.add(source)
    await db.commit()
    return source, True


@router.post("/inbound", dependencies=[Depends(verify_webhook_secret)])
async def inbound_newsletter(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Inbound-parse webhook for Postmark (JSON) and SendGrid (form fields). Emails we
    choose not to ingest still get a 200, since an error makes the provider resend."""
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="Body is not valid JSON")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Expected a JSON object")
        email = from_postmark(payload)
    else:
        email = from_sendgrid(await request.form())

    if not is_allowed_sender(email.sender, settings.newsletter_allowed_senders):
        logger.warning("Ignored inbound newsletter: sender not on the allowlist")
        return {"status": "ignored", "reason": "sender not allowed"}

    newsletter = parse_newsletter(email, now=datetime.utcnow())
    if len(newsletter.body) < MIN_NEWSLETTER_CHARS:
        logger.info("Ignored inbound newsletter %r: only %d chars", newsletter.title, len(newsletter.body))
        return {"status": "ignored", "reason": "too little text"}

    source, needs_processing = await store_newsletter(db, newsletter)
    if needs_processing:
        background_tasks.add_task(process_text_source, str(source.id), newsletter.body)
    return {"status": "accepted" if needs_processing else "duplicate", "source_id": str(source.id)}
