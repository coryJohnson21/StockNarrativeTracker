"""Gmail polling, against a fake IMAP server and a fake database session."""
import asyncio
import imaplib
import logging
import ssl
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from types import SimpleNamespace

import pytest

from app.config import Settings, settings
from app.services import newsletter_inbox
from app.services.newsletter_inbox import InboxError
from app.services.newsletters import from_mime
from app.tasks import newsletter_poll as poll_module
from tests.test_newsletters import APPLE, GMAIL, STORY

PASSWORD = "abcdefghijklmnop"


def make_email(text=STORY, sender="Chip Letter <news@chipletter.com>", subject="Nvidia beats again") -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["Subject"] = subject
    message["Date"] = "Mon, 21 Dec 2026 11:30:00 +0000"
    message.set_content(text)
    return message.as_bytes()


class FakeGmail:
    """The mailbox. Calling it stands in for imaplib.IMAP4_SSL(...)."""

    def __init__(self):
        self.messages: dict[int, bytes] = {}
        self.labels: dict[int, set[str]] = {}
        self.commands: list[tuple] = []
        self.uidvalidity = b"7"
        self.connect_args = None
        self.fail_store = False

    def deliver(self, raw: bytes) -> int:
        uid = max(self.messages, default=0) + 1
        self.messages[uid] = raw
        self.labels[uid] = set()
        return uid

    def __call__(self, host, port, ssl_context, timeout):
        self.connect_args = (host, port, ssl_context, timeout)
        return FakeConnection(self)


class FakeConnection:
    # No close/expunge/copy: calling anything else fails the test.
    def __init__(self, gmail):
        self.gmail = gmail
        self.readonly = None

    def login(self, user, password):
        if password != PASSWORD:
            raise imaplib.IMAP4.error(f"bad credentials {password}")

    def select(self, mailbox, readonly):
        assert mailbox == "INBOX"
        self.readonly = readonly
        return "OK", [b"1"]

    def response(self, code):
        return code, [self.gmail.uidvalidity]

    def create(self, label):
        return "NO", [b"[ALREADYEXISTS]"]

    def logout(self):
        self.gmail.commands.append(("LOGOUT",))

    def uid(self, command, *args):
        gmail = self.gmail
        gmail.commands.append((command, *args))
        if command == "SEARCH":
            uids = [u for u in gmail.messages if args == ("ALL",) or args[1] in gmail.labels[u]]
            return "OK", [" ".join(map(str, uids)).encode()]
        if command == "FETCH":
            uid = int(args[0])
            if args[1] == "(RFC822.SIZE)":
                return "OK", [f"1 (UID {uid} RFC822.SIZE {len(gmail.messages[uid])})".encode()]
            assert args[1] == "(BODY.PEEK[])"  # BODY[] would mark it read
            return "OK", [(b"1 (UID 1 BODY[] {9}", gmail.messages[uid]), b")"]
        assert command == "STORE" and args[1] == "+X-GM-LABELS" and not self.readonly
        if gmail.fail_store:
            raise imaplib.IMAP4.abort("connection dropped")
        for uid in args[0].split(","):
            gmail.labels[int(uid)].add(args[2].strip("()"))
        return "OK", [None]


class FakeDB:
    def __init__(self):
        self.sources = []
        self.down = False

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query):
        if self.down:
            raise ConnectionError(STORY)
        params = list(query.compile().params.values())
        found = next(
            (s for s in self.sources if s.id in params or s.source_metadata["content_hash"] in params), None
        )
        return SimpleNamespace(scalar_one_or_none=lambda: found)

    def add(self, source):
        source.id = uuid.uuid4()
        source.updated_at = datetime.utcnow()
        self.sources.append(source)

    async def commit(self):
        pass


@pytest.fixture
def env(monkeypatch):
    gmail, db = FakeGmail(), FakeDB()
    state = SimpleNamespace(gmail=gmail, db=db, processed=[], result="completed")

    async def fake_process(source_id, text):
        state.processed.append(text)
        source = next(s for s in db.sources if str(s.id) == source_id)
        source.status = state.result

    monkeypatch.setattr(imaplib, "IMAP4_SSL", gmail)
    monkeypatch.setattr(poll_module, "AsyncSessionLocal", db)
    monkeypatch.setattr(poll_module, "process_text_source", fake_process)
    poll_module._failed_attempts.clear()
    for name, value in {
        "newsletter_email": "inbox@gmail.com",
        "newsletter_email_password": "abcd efgh\u00a0ijkl mnop",  # as Google displays it
        "newsletter_allowed_senders": "",
        "newsletter_webhook_secret": "",  # polling must not depend on the webhook
        "openai_api_key": "test",
    }.items():
        monkeypatch.setattr(settings, name, value)
    return state


def poll():
    return asyncio.run(poll_module.poll_newsletters())


def test_direct_subscription_is_ingested_and_labelled(env):
    uid = env.gmail.deliver(make_email())
    result = poll()
    assert (result["ingested"], result["remaining"]) == (1, 0)
    (source,) = env.db.sources
    assert (source.type, source.channel, source.title) == ("newsletter", "Chip Letter", "Nvidia beats again")
    assert source.transcript.content == STORY
    assert env.gmail.labels[uid] == {"murmur-ingested"}
    host, port, context, timeout = env.gmail.connect_args
    assert (host, port) == ("imap.gmail.com", 993)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname and timeout


def test_handled_mail_is_not_fetched_again(env):
    env.gmail.deliver(make_email())
    poll()
    env.gmail.commands.clear()
    assert poll()["ingested"] == 0
    assert not [c for c in env.gmail.commands if c[0] in ("FETCH", "STORE")]


def test_direct_copy_and_forwards_of_one_issue_make_one_source(env):
    env.gmail.deliver(make_email())
    env.gmail.deliver(make_email(GMAIL, "Me <me@example.com>", "Fwd: Nvidia beats again"))
    env.gmail.deliver(make_email(APPLE, "Me <me@example.com>", "Fwd: Nvidia beats again"))
    result = poll()
    assert (result["ingested"], result["duplicates"]) == (1, 2)
    assert len(env.db.sources) == len(env.processed) == 1
    assert all(labels == {"murmur-ingested"} for labels in env.gmail.labels.values())


def test_losing_the_connection_before_labelling_does_not_ingest_twice(env):
    uid = env.gmail.deliver(make_email())
    env.gmail.fail_store = True
    with pytest.raises(InboxError):
        poll()
    env.gmail.fail_store = False
    assert poll()["duplicates"] == 1
    assert len(env.db.sources) == len(env.processed) == 1
    assert env.gmail.labels[uid] == {"murmur-ingested"}


def test_failed_processing_is_retried_then_given_up_on(env):
    uid = env.gmail.deliver(make_email())
    env.result = "failed"
    for _ in range(poll_module.MAX_PROCESSING_ATTEMPTS - 1):
        assert poll()["failed"] == 1
        assert env.gmail.labels[uid] == set()
    poll()
    assert env.gmail.labels[uid] == {"murmur-skipped"}

    env.gmail.labels[uid].clear()  # removing the label asks for another try
    env.result = "completed"
    assert poll()["ingested"] == 1
    assert len(env.db.sources) == 1


def test_database_outage_never_gives_up_or_logs_content(env, caplog):
    caplog.set_level(logging.DEBUG)
    uid = env.gmail.deliver(make_email())
    env.db.down = True
    for _ in range(poll_module.MAX_PROCESSING_ATTEMPTS + 1):
        assert poll()["failed"] == 1
    assert env.gmail.labels[uid] == set()
    assert "ConnectionError" in caplog.text and "Nvidia" not in caplog.text
    env.db.down = False
    assert poll()["ingested"] == 1


def test_interrupted_source_is_left_alone_until_it_is_stale(env):
    uid = env.gmail.deliver(make_email())
    env.result = "processing"  # as if the server died part-way
    poll()
    assert poll()["in_progress"] == 1
    assert env.gmail.labels[uid] == set() and len(env.processed) == 1

    env.db.sources[0].updated_at = datetime.utcnow() - timedelta(hours=2)
    env.result = "completed"
    assert poll()["ingested"] == 1
    assert len(env.db.sources) == 1


def test_backlog_is_taken_oldest_first_over_several_polls(env, monkeypatch):
    monkeypatch.setattr(poll_module, "MAX_MESSAGES_PER_POLL", 2)
    for i in range(3):
        env.gmail.deliver(make_email(f"Issue number {i}. {STORY}"))
    result = poll()
    assert (result["ingested"], result["remaining"]) == (2, 1)
    assert [body[:14] for body in env.processed] == ["Issue number 0", "Issue number 1"]
    assert poll()["ingested"] == 1


def test_oversized_mail_is_never_downloaded(env, monkeypatch):
    monkeypatch.setattr(poll_module, "MAX_MESSAGE_BYTES", 50)
    uid = env.gmail.deliver(make_email())
    assert poll()["skipped"] == 1
    assert env.gmail.labels[uid] == {"murmur-skipped"}
    assert not [c for c in env.gmail.commands if "(BODY.PEEK[])" in c]


def test_short_unlisted_and_unreadable_mail_does_not_block_the_rest(env, monkeypatch):
    monkeypatch.setattr(settings, "newsletter_allowed_senders", "@chipletter.com")
    env.gmail.deliver(make_email("Click to confirm"))
    env.gmail.deliver(make_email(sender="x@evil.com"))
    bad = env.gmail.deliver(b"boom")
    good = env.gmail.deliver(make_email())

    def explode_on_bad(raw):
        if raw == b"boom":
            raise RecursionError
        return from_mime(raw)

    monkeypatch.setattr(poll_module, "from_mime", explode_on_bad)
    result = poll()
    assert (result["skipped"], result["ingested"]) == (3, 1)
    assert env.gmail.labels[bad] == {"murmur-skipped"}
    assert env.gmail.labels[good] == {"murmur-ingested"}


@pytest.mark.parametrize("allowed", ["", "@google.com, @accounts.google.com"])
@pytest.mark.parametrize(
    "sender",
    [
        "Google <no-reply@accounts.google.com>",
        "Google <No-Reply@Accounts.Google.COM>",
        "Google Account Team <account-noreply@google.com>",
        "no-reply@accounts.google.com",
    ],
)
def test_google_account_mail_is_always_skipped(env, monkeypatch, sender, allowed):
    monkeypatch.setattr(settings, "newsletter_allowed_senders", allowed)
    uid = env.gmail.deliver(make_email(sender=sender, subject="Security alert"))
    assert poll()["skipped"] == 1
    assert env.gmail.labels[uid] == {"murmur-skipped"}
    assert env.db.sources == env.processed == []


@pytest.mark.parametrize(
    "sender",
    [
        "News <news@notgoogle.com>",
        "News <news@google.com.example.com>",
        "News <news@accounts-google.com>",
        "Google <news@chipletter.com>",  # the display name proves nothing
        '"no-reply@accounts.google.com" <news@chipletter.com>',
    ],
)
def test_mail_that_only_resembles_google_is_ingested(env, sender):
    uid = env.gmail.deliver(make_email(sender=sender, subject="Security alert"))
    assert poll()["ingested"] == 1
    assert env.gmail.labels[uid] == {"murmur-ingested"}


def test_forwarded_mail_is_judged_on_the_forwarder_not_the_original_sender(env):
    text = (
        "---------- Forwarded message ---------\n"
        "From: Google <no-reply@google.com>\n"
        "Date: Mon, Dec 21, 2026 at 6:30 AM\n"
        "Subject: Google Cloud newsletter\n"
        "To: <me@example.com>\n\n" + STORY
    )
    env.gmail.deliver(make_email(text, "Me <me@example.com>", "Fwd: Google Cloud newsletter"))
    assert poll()["ingested"] == 1
    assert env.db.sources[0].channel == "Google"  # the forwarded header was recognised


def test_renumbered_inbox_is_not_labelled(env):
    uid = env.gmail.deliver(make_email())
    with pytest.raises(InboxError):
        newsletter_inbox.label_messages("inbox@gmail.com", PASSWORD, "6", {uid: "murmur-ingested"})
    assert env.gmail.labels[uid] == set()


def test_rejected_password_is_not_in_the_error(env, monkeypatch):
    monkeypatch.setattr(settings, "newsletter_email_password", "wrong-secret")
    with pytest.raises(InboxError) as error:
        poll()
    assert "app password" in str(error.value) and "wrong-secret" not in str(error.value)
    assert error.value.__suppress_context__  # nor in the logged traceback
    assert env.gmail.commands == [("LOGOUT",)]


@pytest.mark.parametrize("name", ["newsletter_email", "newsletter_email_password", "openai_api_key"])
def test_nothing_connects_while_a_setting_is_missing(env, monkeypatch, name):
    monkeypatch.setattr(settings, name, " ")
    assert poll()["status"] != "ok"
    assert env.gmail.connect_args is None


def test_env_names(monkeypatch):
    monkeypatch.setenv("NEWSLETTER_EMAIL", "a@gmail.com")
    monkeypatch.setenv("NEWSLETTER_EMAIL_PASSWORD", "x")
    assert Settings(_env_file=None).has_newsletter_inbox


# --- MIME -------------------------------------------------------------------


def test_from_mime_decodes_headers_and_joins_split_html():
    raw = (
        b"From: =?utf-8?q?Chip_L=C3=A9tter?= <n@c.com>\r\nSubject: =?utf-8?b?TnZpZGlhIOKGkQ==?=\r\n"
        b"Date: Mon, 21 Dec 2026 11:30:00 +0000\r\nMIME-Version: 1.0\r\n"
        b"Content-Type: multipart/mixed; boundary=b\r\n\r\n"
        b"--b\r\nContent-Type: text/html; charset=no-such-charset\r\n\r\n<p>one</p>\r\n"
        b"--b\r\nContent-Type: image/png\r\nContent-Disposition: inline\r\n\r\nxx\r\n"
        b"--b\r\nContent-Type: text/html; charset=iso-8859-1\r\n\r\n<p>caf\xe9</p>\r\n"
        b"--b\r\nContent-Type: text/html\r\nContent-Disposition: attachment; filename=a.html\r\n\r\nno\r\n--b--\r\n"
    )
    email = from_mime(raw)
    assert email.sender == "Chip Létter <n@c.com>"
    assert email.subject == "Nvidia ↑"
    assert "one" in email.html and "café" in email.html and "no" not in email.html
    assert email.text == ""


def test_from_mime_output_is_always_storable():
    email = from_mime(b"From: \xff\xfe <a@b.com>\nSubject: \xff\xfe\n\nbody \xff")
    for value in (email.sender, email.subject, email.text):
        value.encode("utf-8")
