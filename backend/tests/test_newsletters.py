import base64
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_db
from app.routers import newsletters as router_module
from app.services.momentum import MEDIA_CHANNEL_SOURCE_TYPES, is_excluded_source_type
from app.services.newsletters import (
    InboundEmail,
    clean_subject,
    content_hash,
    from_sendgrid,
    html_to_text,
    is_allowed_sender,
    parse_newsletter,
    parse_published_at,
    strip_footer,
    strip_forwarding,
)

NOW = datetime(2026, 12, 21, 18, 0)
STORY = (
    "Nvidia rallied after its data center guidance beat expectations. Analysts said demand from "
    "hyperscalers remains ahead of supply into next year.\n\n"
    "Meanwhile Micron warned that memory prices could soften in the spring, and the stock slipped "
    "three percent in late trading as investors reassessed the cycle."
)

GMAIL = f"""fyi, good one today

---------- Forwarded message ---------
From: **Chip Letter** <news@chipletter.com>
Date: Mon, Dec 21, 2026 at 6:30\u202fAM
Subject: Nvidia beats again
To: <me@example.com>


{STORY}"""

APPLE = f"""Begin forwarded message:

> From: Chip Letter <news@chipletter.com>
> Subject: Nvidia beats again
> Date: December 21, 2026 at 6:30:00 AM EST
> To: me@example.com
>
""" + "\n".join(f"> {line}" for line in STORY.split("\n"))

OUTLOOK = f"""________________________________
From: Chip Letter <news@chipletter.com>
Sent: Monday, December 21, 2026 6:30 AM
To: me@example.com
Subject: Nvidia beats again

{STORY}"""


@pytest.mark.parametrize("text", [GMAIL, APPLE, OUTLOOK], ids=["gmail", "apple", "outlook"])
def test_forwards_from_each_client_reduce_to_the_same_issue(text):
    parsed = parse_newsletter(
        InboundEmail(
            sender="Me <me@example.com>",
            subject="Fwd: Nvidia beats again",
            date="Mon, 21 Dec 2026 09:00:00 -0500",
            text=text,
        ),
        now=NOW,
    )
    assert parsed.body == STORY
    assert parsed.title == "Nvidia beats again"
    assert parsed.channel == "Chip Letter"
    assert parsed.published_at == datetime(2026, 12, 21, 11, 30)  # 6:30 at -0500
    assert parsed.content_hash == content_hash(STORY)


def test_directly_received_newsletter_keeps_its_own_headers():
    parsed = parse_newsletter(
        InboundEmail(
            sender='"Chip Letter" <news@chipletter.com>',
            subject="Nvidia beats again",
            date="Mon, 21 Dec 2026 11:30:00 +0000",
            text=STORY,
        ),
        now=NOW,
    )
    assert (parsed.body, parsed.channel) == (STORY, "Chip Letter")
    assert parsed.published_at == datetime(2026, 12, 21, 11, 30)


def test_nested_forward_uses_the_innermost_headers():
    outer = "From: A <a@x.com>\nDate: Mon, Dec 21, 2026 at 8:00 AM\nSubject: Fwd: Nvidia beats again\n\n"
    body, headers = strip_forwarding(outer + GMAIL)
    assert body == STORY
    assert "Chip Letter" in headers["from"]


def test_wrapped_recipient_line_is_not_left_in_the_body():
    text = (
        "From: Chip Letter <news@chipletter.com>\nDate: Mon, Dec 21, 2026 at 6:30 AM\n"
        "To: Someone <a@example.com>,\nAnother <b@example.com>\nSubject: Hi\n\n" + STORY
    )
    assert strip_forwarding(text)[0] == STORY


def test_email_quoted_deep_in_a_newsletter_is_not_treated_as_a_forward():
    text = "word " * 600 + "\nFrom: Tim\nDate: 2019\nSubject: Leaked memo\n\nthe memo"
    assert strip_forwarding(text) == (text, {})


def test_prose_starting_with_from_is_not_a_header_block():
    text = "From: the desk of the editor\n\nMarkets rose today."
    assert strip_forwarding(text) == (text, {})


def test_html_forward_survives_inline_tags_and_drops_hidden_text():
    html = f"""<!DOCTYPE html><html><head><style>p{{color:red}}</style></head><body><!-- c -->
      <div class="gmail_attr">---------- Forwarded message ---------<br>
      From: <strong>Chip Letter</strong> <span>&lt;<a href="mailto:n@c.com">n@c.com</a>&gt;</span><br>
      Date: Mon, Dec 21, 2026 at 6:30&#8239;AM<br>Subject: Nvidia beats again<br>To: &lt;me@example.com&gt;<br></div><br>
      <div style="display:none">Preheader teaser</div>
      <table><tr><td><p>{STORY.replace(chr(10) * 2, "</p><p>")}</p></td></tr></table>
      <p>You're receiving this because you signed up. <a href="https://x.com/u?t=1">Unsubscribe</a></p>
      </body></html>"""
    parsed = parse_newsletter(InboundEmail(sender="me@example.com", html=html), now=NOW)
    assert parsed.body == STORY
    assert parsed.channel == "Chip Letter"
    assert parsed.title == "Nvidia beats again"


def test_html_to_text_keeps_table_cells_apart():
    assert html_to_text("<table><tr><td>NVDA</td><td>+3%</td></tr></table>") == "NVDA +3%"


def test_html_to_text_drops_doctype_and_comments():
    html = "<!DOCTYPE html><html><body><!--[if mso]>x<![endif]--><p>Hi</p></body></html>"
    assert html_to_text(html) == "Hi"


def test_plain_text_is_used_when_html_has_nothing_in_it():
    email = InboundEmail(sender="a@b.com", html="<img src='x.png'>", text=STORY)
    assert parse_newsletter(email, now=NOW).body == STORY


def test_strip_footer():
    text = f"View this email in your browser\n{STORY}\nUnsubscribe | Manage your preferences\n1 Main St"
    assert strip_footer(text) == STORY


def test_an_unsubscribe_link_at_the_top_does_not_cut_the_issue():
    assert strip_footer(f"Unsubscribe here\n{STORY}") == STORY


def test_content_hash_ignores_tracking_links_and_wrapping():
    a = "Nvidia beat. https://t.co/abc?u=1\nMicron fell."
    b = "Nvidia  beat.\n\nhttps://t.co/zzz?u=2 Micron\nfell."
    assert content_hash(a) == content_hash(b)
    assert content_hash(a) != content_hash("Nvidia missed. Micron fell.")


@pytest.mark.parametrize("raw", ["Fwd: Hi", "FW: RE: Hi", "Fwd: Fwd: Hi", "Hi"])
def test_clean_subject(raw):
    assert clean_subject(raw) == "Hi"


@pytest.mark.parametrize(
    "forwarded, received, expected",
    [
        ("Mon, 21 Dec 2026 06:30:00 -0500", "", datetime(2026, 12, 21, 11, 30)),
        ("21 December 2026 at 06:30:00 GMT", "", datetime(2026, 12, 21, 6, 30)),
        ("gibberish", "Mon, 21 Dec 2026 09:00:00 -0500", datetime(2026, 12, 21, 14, 0)),
        ("", "", NOW),
        # A date in the future would sit outside every trailing window.
        ("", "Fri, 01 Jan 2100 00:00:00 +0000", NOW),
    ],
)
def test_parse_published_at(forwarded, received, expected):
    assert parse_published_at(forwarded, received, NOW) == expected


@pytest.mark.parametrize(
    "sender, allowed, ok",
    [
        ("Me <me@example.com>", "", True),
        ("Me <ME@example.com>", "me@example.com", True),
        ("news@sub.com", "me@example.com, @sub.com", True),
        ("x@evil.com", "me@example.com, @sub.com", False),
        ("x@notsub.com", "@sub.com", False),
    ],
)
def test_is_allowed_sender(sender, allowed, ok):
    assert is_allowed_sender(sender, allowed) is ok


def test_newsletters_count_as_news():
    assert "newsletter" in MEDIA_CHANNEL_SOURCE_TYPES["news"]
    assert not is_excluded_source_type("newsletter")


# --- Webhook ----------------------------------------------------------------


class _FakeDB:
    """Stands in for the session: remembers added sources and answers the dedupe
    query with the one whose hash was asked for."""

    def __init__(self):
        self.sources = []

    async def execute(self, query):
        params = query.compile().params.values()
        found = next((s for s in self.sources if s.source_metadata["content_hash"] in params), None)
        return SimpleNamespace(scalar_one_or_none=lambda: found)

    def add(self, source):
        source.id = uuid.uuid4()
        self.sources.append(source)

    async def commit(self):
        pass


@pytest.fixture
def webhook(monkeypatch):
    monkeypatch.setattr(settings, "newsletter_webhook_secret", "s3cret")
    monkeypatch.setattr(settings, "newsletter_allowed_senders", "")
    processed = []

    async def fake_process(source_id, text):
        processed.append((source_id, text))

    monkeypatch.setattr(router_module, "process_text_source", fake_process)
    db = _FakeDB()
    app = FastAPI()
    app.include_router(router_module.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    return SimpleNamespace(client=TestClient(app), db=db, processed=processed)


URL = "/api/newsletters/inbound"
AUTH = {"X-Webhook-Secret": "s3cret"}
POSTMARK = {
    "From": "me@example.com",
    "Subject": "Fwd: Nvidia beats again",
    "Date": "Mon, 21 Dec 2026 09:00:00 -0500",
    "TextBody": GMAIL,
    "HtmlBody": "",
}


def test_postmark_email_becomes_a_newsletter_source(webhook):
    response = webhook.client.post(URL, json=POSTMARK, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    (source,) = webhook.db.sources
    assert (source.type, source.channel, source.status) == ("newsletter", "Chip Letter", "pending")
    assert source.transcript.content == STORY  # recoverable by reprocess_stuck
    assert webhook.processed == [(str(source.id), STORY)]


def test_sendgrid_form_is_accepted_with_basic_auth(webhook):
    token = base64.b64encode(b"murmur:s3cret").decode()
    form = {"from": "me@example.com", "subject": "Fwd: x", "text": GMAIL,
            "headers": "Date: Mon, 21 Dec 2026 09:00:00 -0500\nFrom: me@example.com"}
    assert from_sendgrid(form).date == "Mon, 21 Dec 2026 09:00:00 -0500"
    response = webhook.client.post(URL, data=form, headers={"Authorization": f"Basic {token}"})
    assert response.json()["status"] == "accepted"
    assert webhook.db.sources[0].published_at == datetime(2026, 12, 21, 11, 30)


def test_reforward_is_deduplicated_even_from_another_client(webhook):
    first = webhook.client.post(URL, json=POSTMARK, headers=AUTH).json()
    second = webhook.client.post(URL, json={**POSTMARK, "TextBody": APPLE}, headers=AUTH).json()
    assert second == {"status": "duplicate", "source_id": first["source_id"]}
    assert len(webhook.db.sources) == len(webhook.processed) == 1


def test_reforwarding_a_failed_issue_retries_it(webhook):
    webhook.client.post(URL, json=POSTMARK, headers=AUTH)
    webhook.db.sources[0].status = "failed"
    assert webhook.client.post(URL, json=POSTMARK, headers=AUTH).json()["status"] == "accepted"
    assert len(webhook.db.sources) == 1
    assert len(webhook.processed) == 2


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Webhook-Secret": "wrong"}, {"Authorization": "Basic !!!"}, {"Authorization": "Bearer s3cret"}],
)
def test_bad_secret_is_rejected(webhook, headers):
    assert webhook.client.post(URL, json=POSTMARK, headers=headers).status_code == 401
    assert webhook.db.sources == []


def test_endpoint_is_off_until_a_secret_is_configured(webhook, monkeypatch):
    monkeypatch.setattr(settings, "newsletter_webhook_secret", "")
    assert webhook.client.post(URL, json=POSTMARK, headers={"X-Webhook-Secret": ""}).status_code == 503


def test_unlisted_sender_and_empty_email_are_ignored_without_an_error(webhook, monkeypatch):
    assert webhook.client.post(URL, json={**POSTMARK, "TextBody": "hi"}, headers=AUTH).json()["status"] == "ignored"
    monkeypatch.setattr(settings, "newsletter_allowed_senders", "someone@else.com")
    response = webhook.client.post(URL, json=POSTMARK, headers=AUTH)
    assert (response.status_code, response.json()["status"]) == (200, "ignored")
    assert webhook.db.sources == webhook.processed == []
