"""Outbound email through whichever provider EMAIL_PROVIDER names: "resend" (HTTP
API) or "smtp" (any mail server). Addresses and credentials come from settings."""
import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from typing import Optional

import httpx

from app.config import settings

RESEND_URL = "https://api.resend.com/emails"
_TIMEOUT_SECONDS = 30
# Port 465 speaks TLS from the first byte; every other port upgrades with STARTTLS.
_IMPLICIT_TLS_PORT = 465


class EmailNotConfigured(RuntimeError):
    pass


def recipients(raw: str) -> list[str]:
    return [a.strip() for a in raw.split(",") if a.strip()]


def missing_settings() -> list[str]:
    """Names of the env vars still needed before email can be sent; empty when ready."""
    provider = settings.email_provider.strip().lower()
    if provider not in ("resend", "smtp"):
        return ["EMAIL_PROVIDER (resend or smtp)"]
    missing = []
    if not settings.email_from.strip():
        missing.append("EMAIL_FROM")
    if not recipients(settings.email_to):
        missing.append("EMAIL_TO")
    if provider == "resend" and not settings.resend_api_key.strip():
        missing.append("RESEND_API_KEY")
    if provider == "smtp" and not settings.smtp_host.strip():
        missing.append("SMTP_HOST")
    return missing


async def _send_resend(subject: str, html: str, text: str, idempotency_key: Optional[str]) -> None:
    headers = {"Authorization": f"Bearer {settings.resend_api_key}"}
    if idempotency_key:
        # Resend drops a repeat of the same key within 24h, so a retry after a
        # timeout can't deliver the message twice.
        headers["Idempotency-Key"] = idempotency_key
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.post(
            RESEND_URL,
            headers=headers,
            json={
                "from": settings.email_from,
                "to": recipients(settings.email_to),
                "subject": subject,
                "html": html,
                "text": text,
            },
        )
    if response.is_error:
        raise RuntimeError(f"Resend rejected the email ({response.status_code}): {response.text[:300]}")


def _send_smtp(subject: str, html: str, text: str) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from
    message["To"] = ", ".join(recipients(settings.email_to))
    message.set_content(text)
    message.add_alternative(html, subtype="html")

    context = ssl.create_default_context()
    if settings.smtp_port == _IMPLICIT_TLS_PORT:
        server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=_TIMEOUT_SECONDS, context=context)
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=_TIMEOUT_SECONDS)
    with server:
        if settings.smtp_port != _IMPLICIT_TLS_PORT:
            server.starttls(context=context)
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)


async def send_email(subject: str, html: str, text: str, idempotency_key: Optional[str] = None) -> None:
    """Send to EMAIL_TO. Raises EmailNotConfigured when settings are incomplete, and
    whatever the provider raised when it refuses the message."""
    missing = missing_settings()
    if missing:
        raise EmailNotConfigured(f"Email is not configured; set {', '.join(missing)}")
    subject = " ".join(subject.split())  # a header can't hold a newline
    if settings.email_provider.strip().lower() == "resend":
        await _send_resend(subject, html, text, idempotency_key)
    else:
        await asyncio.to_thread(_send_smtp, subject, html, text)
