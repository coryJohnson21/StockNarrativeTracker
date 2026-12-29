"""Turn an inbound (usually forwarded) newsletter email into clean text.

Pure functions only: the webhook (routers/newsletters.py) and the Gmail poller
(tasks/newsletter_poll.py) do the I/O. Postmark's inbound JSON, SendGrid's Inbound
Parse form fields and raw MIME messages all reduce to an InboundEmail.
"""
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser, HeaderParser
from email.utils import parseaddr, parsedate_to_datetime
from typing import Mapping, Optional

from bs4 import BeautifulSoup, NavigableString

# Less text than this after cleaning is a confirmation email or an image-only
# issue, not something worth paying an extraction call for.
MIN_NEWSLETTER_CHARS = 200

# A forwarded-header block is only believed near the top of the email. Further down
# it is a newsletter quoting an email, and cutting there would drop real content.
_MAX_FORWARD_NOTE_CHARS = 2000
_MAX_NESTED_FORWARDS = 5

# Exact domains, so lookalikes such as notgoogle.com don't match.
_GOOGLE_ACCOUNT_DOMAINS = {"google.com", "accounts.google.com"}


@dataclass
class InboundEmail:
    sender: str = ""  # raw From header, "Name <address>"
    subject: str = ""
    date: str = ""
    text: str = ""
    html: str = ""


@dataclass
class Newsletter:
    title: str
    channel: str
    body: str
    published_at: datetime  # naive UTC, like every other timestamp in the schema
    content_hash: str


def from_postmark(payload: Mapping) -> InboundEmail:
    def field(name: str) -> str:
        value = payload.get(name)
        return value if isinstance(value, str) else ""

    return InboundEmail(
        sender=field("From"),
        subject=field("Subject"),
        date=field("Date"),
        text=field("TextBody"),
        html=field("HtmlBody"),
    )


def from_sendgrid(form: Mapping) -> InboundEmail:
    def field(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    return InboundEmail(
        sender=field("from"),
        subject=field("subject"),
        # SendGrid has no date field, only the raw header blob.
        date=HeaderParser().parsestr(field("headers")).get("Date", "") or "",
        text=field("text"),
        html=field("html"),
    )


def _encodable(text: str) -> str:
    """Undecodable header bytes surface as lone surrogates, which Postgres rejects."""
    return text.encode("utf-8", "replace").decode()


def _mime_header(message: EmailMessage, name: str) -> str:
    try:
        value = str(message[name] or "")
    except Exception:  # the structured header parser raises assorted errors on garbage
        value = next((str(v) for k, v in message.raw_items() if k.lower() == name.lower()), "")
    return _encodable(re.sub(r"\s+", " ", value).strip())


def _mime_text(part: EmailMessage) -> str:
    payload = part.get_payload(decode=True) or b""
    try:
        text = payload.decode(part.get_content_charset() or "utf-8", "replace")
    except (LookupError, ValueError):  # unknown or malformed charset name
        text = payload.decode("utf-8", "replace")
    return _encodable(text)


def from_mime(raw: bytes) -> InboundEmail:
    """A raw RFC 822 message, as fetched over IMAP. All inline text parts are joined,
    because Apple Mail splits one HTML body around each inline image."""
    message = BytesParser(policy=policy.default).parsebytes(raw)
    parts: dict[str, list[str]] = {"text/plain": [], "text/html": []}
    for part in message.walk():
        if part.get_content_type() in parts and part.get_content_disposition() != "attachment":
            parts[part.get_content_type()].append(_mime_text(part))
    return InboundEmail(
        sender=_mime_header(message, "From"),
        subject=_mime_header(message, "Subject"),
        date=_mime_header(message, "Date"),
        text="\n".join(parts["text/plain"]),
        html="\n".join(parts["text/html"]),
    )


def sender_address(sender: str) -> str:
    return parseaddr(sender)[1].strip().lower()


def is_allowed_sender(sender: str, allowed: str) -> bool:
    """`allowed` is a comma-separated list of addresses or @domains; empty = anyone."""
    entries = [e.strip().lower() for e in allowed.split(",") if e.strip()]
    if not entries:
        return True
    address = sender_address(sender)
    return any(address.endswith(e) if e.startswith("@") else address == e for e in entries)


def is_google_account_mail(sender: str) -> bool:
    """Security alerts and setup reminders about the inbox's own Google account. Pass
    the outer From header: a forwarded email is judged on who forwarded it."""
    return sender_address(sender).rpartition("@")[2] in _GOOGLE_ACCOUNT_DOMAINS


# --- HTML -> text -----------------------------------------------------------

_BLOCK_TAGS = [
    "address", "article", "blockquote", "div", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "ol", "p", "section", "table", "tr", "ul",
]
_INVISIBLE = re.compile("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]")
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.I)


def html_to_text(html: str) -> str:
    """Block-aware conversion: inline tags must not break lines, or a forwarded
    "From: <b>Name</b> &lt;address&gt;" header would be split past recognition."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head", "title"]):
        tag.decompose()
    # Preheader text: hidden in the mail client, usually a duplicate of the teaser.
    for tag in soup.find_all(style=_HIDDEN_STYLE):
        if not tag.decomposed:
            tag.decompose()
    for node in soup.find_all(string=True):
        if type(node) is not NavigableString:  # comments, doctype
            node.extract()
        else:
            node.replace_with(NavigableString(re.sub(r"\s+", " ", node)))
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(["td", "th"]):
        tag.append(" ")
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return _tidy(soup.get_text())


def _tidy(text: str) -> str:
    # Postgres text columns reject NUL.
    text = _INVISIBLE.sub("", text).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --- Forwarding headers -----------------------------------------------------

_HEADER_LINE = re.compile(
    r"^(?P<quote>(?:>\s?)*)\*{0,2}(?P<name>From|Date|Sent|Subject|To|Cc|Reply-To)\s*:\*{0,2}\s*(?P<value>.*)$",
    re.I,
)
_SUBJECT_PREFIX = re.compile(r"^\s*(?:(?:fwd?|fw|re)\s*:\s*)+", re.I)


def clean_subject(subject: str) -> str:
    return _SUBJECT_PREFIX.sub("", subject or "").strip()


def _parse_header_block(lines: list[str], start: int) -> Optional[tuple[dict[str, str], int]]:
    """Headers beginning at `start` and the index of the first body line, or None if
    this isn't a forwarded-message header block."""
    headers: dict[str, str] = {}
    last = None
    i = end = start
    while i < len(lines):
        match = _HEADER_LINE.match(lines[i])
        if match and match["name"].lower() not in headers:
            last = match["name"].lower()
            headers[last] = match["value"].strip()
            end = i + 1
        elif not lines[i].strip(" >"):
            pass  # some clients put a blank line between headers
        elif last and end == i and any(_HEADER_LINE.match(n) for n in lines[i + 1:i + 3]):
            headers[last] = f"{headers[last]} {lines[i].strip(' >')}".strip()  # wrapped value
            end = i + 1
        else:
            break
        i += 1
    if "from" in headers and "subject" in headers and ("date" in headers or "sent" in headers):
        return headers, end
    return None


def strip_forwarding(text: str) -> tuple[str, dict[str, str]]:
    """Drop everything up to and including the forwarded-message header block (the
    forwarder's note, the "Forwarded message" marker, the headers), returning the
    original body and the original headers. Matching on the headers themselves covers
    Gmail, Apple Mail and Outlook, whose marker lines all differ. An email that was
    not forwarded comes back unchanged with no headers."""
    found: dict[str, str] = {}
    for _ in range(_MAX_NESTED_FORWARDS):
        lines = text.split("\n")
        offset = 0
        for i, line in enumerate(lines):
            if offset > _MAX_FORWARD_NOTE_CHARS:
                return text, found
            match = _HEADER_LINE.match(line)
            if match and match["name"].lower() == "from":
                block = _parse_header_block(lines, i)
                if block:
                    found, end = block
                    body = lines[end:]
                    if match["quote"]:
                        body = [re.sub(r"^>\s?", "", b) for b in body]
                    text = "\n".join(body).strip()
                    break
            offset += len(line) + 1
        else:
            return text, found
    return text, found


# --- Footers ----------------------------------------------------------------

_FOOTER_START = re.compile(
    r"\bunsubscribe\b|you(?:'re|’re| are) receiving this|you received this (?:e-?mail|newsletter|message)"
    r"|(?:manage|update) your (?:e-?mail )?(?:preferences|subscription)",
    re.I,
)
_BOILERPLATE = re.compile(
    r"view (?:this (?:e-?mail|newsletter|post) )?(?:in|on) (?:your |the |a )?(?:browser|web|online)|read (?:in|on) (?:the )?app\b"
    r"|having trouble viewing|^sent from my \w+",
    re.I,
)
# Longer lines are prose that happens to mention unsubscribing.
_MAX_BOILERPLATE_LINE = 250


def strip_footer(text: str) -> str:
    """Cut from the first unsubscribe-style line in the second half of the email, and
    drop single boilerplate lines ("View in browser") wherever they appear."""
    kept: list[str] = []
    offset = 0
    for line in text.split("\n"):
        if len(line) <= _MAX_BOILERPLATE_LINE:
            if _FOOTER_START.search(line):
                if offset >= len(text) / 2:
                    break
                offset += len(line) + 1
                continue
            if _BOILERPLATE.search(line):
                offset += len(line) + 1
                continue
        kept.append(line)
        offset += len(line) + 1
    return _tidy("\n".join(kept))


# --- Dates ------------------------------------------------------------------

_DATE_FORMATS = tuple(
    f"{day} {time}"
    for day in ("%b %d %Y", "%B %d %Y", "%d %b %Y", "%d %B %Y", "%m/%d/%Y")
    for time in ("%I:%M %p", "%I:%M:%S %p", "%H:%M", "%H:%M:%S")
)


def _parse_rfc_date(value: str) -> Optional[datetime]:
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None


def _to_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def parse_published_at(forwarded: str, received: str, now: datetime) -> datetime:
    """When the newsletter was originally sent. Mail clients write the forwarded date
    in the forwarder's local time without an offset, so the outer Date header (sent
    from the same client) supplies it. Never later than `now`."""
    outer = _parse_rfc_date(received) if received else None
    candidates = []
    if forwarded:
        original = _parse_rfc_date(forwarded) if re.search(r"[+-]\d{4}\b", forwarded) else None
        if original is None:
            value = re.sub(r"\s+", " ", forwarded).strip()
            value = re.sub(r"^[A-Za-z]+,\s*", "", value)  # weekday
            value = re.sub(r"\s(?!AM$|PM$)(?:[A-Z]{2,5}|(?:GMT|UTC)[+-][\d:]+)$", "", value)
            value = value.replace(" at ", " ").replace(",", "")
            for fmt in _DATE_FORMATS:
                try:
                    original = datetime.strptime(value, fmt)
                    break
                except ValueError:
                    continue
            if original is not None and outer is not None:
                original = original.replace(tzinfo=outer.tzinfo)
        candidates.append(original)
    candidates.append(outer)
    for candidate in candidates:
        if candidate is not None:
            return min(_to_naive_utc(candidate), now)
    return now


# --- Putting it together ----------------------------------------------------

def content_hash(body: str) -> str:
    """Identity of an issue, stable across re-forwards. Links carry per-recipient
    tracking tokens and clients re-wrap lines, so only the words count."""
    words = re.sub(r"https?://\S+", " ", body.lower())
    return hashlib.sha256(re.sub(r"[\W_]+", "", words).encode()).hexdigest()


def parse_newsletter(email: InboundEmail, now: Optional[datetime] = None) -> Newsletter:
    # HTML first: the plain-text part of a newsletter is mostly tracking URLs, and
    # some senders leave it as a "view in browser" stub.
    text = html_to_text(email.html) if email.html.strip() else ""
    if len(text) < MIN_NEWSLETTER_CHARS and email.text.strip():
        text = _tidy(email.text)

    body, forwarded = strip_forwarding(text)
    body = strip_footer(body)

    # Gmail's plain-text part bolds the sender with asterisks.
    sender = (forwarded.get("from") or email.sender).replace("*", "")
    # Outlook writes "Name [mailto:address]" or "Name <address<mailto:address>>".
    name = re.split(r"[<\[]", sender, maxsplit=1)[0].strip(" \"'")
    subject = clean_subject(forwarded.get("subject", "")) or clean_subject(email.subject)
    return Newsletter(
        title=subject or "Untitled newsletter",
        channel=name or sender_address(sender) or "Newsletter",
        body=body,
        published_at=parse_published_at(
            forwarded.get("date") or forwarded.get("sent") or "", email.date, now or datetime.utcnow()
        ),
        content_hash=content_hash(body),
    )
