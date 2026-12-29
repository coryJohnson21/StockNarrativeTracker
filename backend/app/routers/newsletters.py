import base64
import binascii
import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.services.newsletters import from_postmark, from_sendgrid
from app.tasks.newsletter_ingest import screen_email, store_newsletter
from app.tasks.processing import process_text_source

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/newsletters", tags=["newsletters"])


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

    newsletter, reason = screen_email(email)
    if newsletter is None:
        logger.info("Ignored inbound newsletter: %s", reason)
        return {"status": "ignored", "reason": reason}

    source, needs_processing = await store_newsletter(db, newsletter)
    if needs_processing:
        background_tasks.add_task(process_text_source, str(source.id), newsletter.body)
    return {"status": "accepted" if needs_processing else "duplicate", "source_id": str(source.id)}
