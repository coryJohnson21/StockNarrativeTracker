"""Blocking IMAP access to the dedicated newsletter Gmail inbox. Call from a thread.

What has been handled is recorded as a Gmail label on the message itself, not as the
read flag, so opening a newsletter in Gmail doesn't hide it from Murmur. Nothing here
deletes mail; note that IMAP's CLOSE can expunge, so sessions end with LOGOUT only.
"""
import imaplib
import re
import ssl
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Iterator, Mapping, Optional

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
_TIMEOUT_SECONDS = 60

INGESTED_LABEL = "murmur-ingested"
SKIPPED_LABEL = "murmur-skipped"
LABELS = (INGESTED_LABEL, SKIPPED_LABEL)


class InboxError(Exception):
    """Safe to log: never carries credentials or message content."""


@dataclass
class InboxMessage:
    uid: int
    raw: Optional[bytes]  # None when over the size limit


@dataclass
class Batch:
    uidvalidity: str = ""  # UIDs only mean anything within one of these
    messages: list[InboxMessage] = field(default_factory=list)
    remaining: int = 0  # unhandled messages beyond the cap


def _check(response: tuple, action: str) -> list:
    status, data = response
    if status != "OK":
        raise InboxError(f"Gmail refused to {action}")
    return data


@contextmanager
def _inbox(address: str, password: str, readonly: bool) -> Iterator[tuple[imaplib.IMAP4_SSL, str]]:
    # The explicit context matters: imaplib's default one doesn't verify certificates.
    try:
        imap = imaplib.IMAP4_SSL(
            IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=_TIMEOUT_SECONDS
        )
    except (OSError, imaplib.IMAP4.error) as e:
        raise InboxError(f"Could not connect to {IMAP_HOST} ({type(e).__name__})") from None
    try:
        try:
            # Google displays app passwords in groups separated by (non-breaking) spaces.
            imap.login(address.strip(), "".join(password.split()))
        except (imaplib.IMAP4.error, UnicodeError):
            raise InboxError(
                "Gmail sign-in failed; check NEWSLETTER_EMAIL and that NEWSLETTER_EMAIL_PASSWORD is an app password"
            ) from None
        _check(imap.select("INBOX", readonly=readonly), "open the inbox")
        yield imap, (imap.response("UIDVALIDITY")[1][0] or b"").decode()
    except (OSError, imaplib.IMAP4.error) as e:
        raise InboxError(f"Connection to {IMAP_HOST} failed ({type(e).__name__})") from None
    finally:
        with suppress(Exception):
            imap.logout()


def _search(imap: imaplib.IMAP4_SSL, *criteria: str) -> set[int]:
    data = _check(imap.uid("SEARCH", *criteria), "search the inbox")
    return {int(uid) for uid in (data[0] or b"").split()}


def fetch_unhandled(address: str, password: str, limit: int, max_bytes: int) -> Batch:
    """The oldest `limit` inbox messages without a Murmur label, left unread."""
    with _inbox(address, password, readonly=True) as (imap, uidvalidity):
        for label in LABELS:
            imap.create(label)  # answers NO when it already exists, which is fine
        pending = _search(imap, "ALL")
        for label in LABELS:
            pending -= _search(imap, "X-GM-LABELS", label)
        uids = sorted(pending)[:limit]
        batch = Batch(uidvalidity=uidvalidity, remaining=len(pending) - len(uids))
        for uid in uids:
            data = _check(imap.uid("FETCH", str(uid), "(RFC822.SIZE)"), "report a message size")
            size = re.search(rb"RFC822\.SIZE (\d+)", data[0] or b"")
            if size is None:
                continue  # moved or deleted since the search
            if int(size[1]) > max_bytes:
                batch.messages.append(InboxMessage(uid, None))
                continue
            data = _check(imap.uid("FETCH", str(uid), "(BODY.PEEK[])"), "return a message")
            raw = next((item[1] for item in data if isinstance(item, tuple)), None)
            if raw is not None:
                batch.messages.append(InboxMessage(uid, raw))
        return batch


def label_messages(address: str, password: str, uidvalidity: str, labels: Mapping[int, str]) -> None:
    """Mark messages as handled. Uses its own connection, since processing a batch
    can take long enough for Gmail to drop the one that fetched it."""
    with _inbox(address, password, readonly=False) as (imap, current):
        if current != uidvalidity:
            raise InboxError("Inbox was renumbered during the poll; messages stay unlabelled until the next one")
        for label in LABELS:
            uids = sorted(uid for uid, wanted in labels.items() if wanted == label)
            if uids:
                _check(
                    imap.uid("STORE", ",".join(map(str, uids)), "+X-GM-LABELS", f"({label})"), "label messages"
                )
