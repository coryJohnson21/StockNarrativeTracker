import asyncio
import json
import uuid
from datetime import date, datetime, time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy.dialects import postgresql

from app.config import settings
from app.services import digest, email
from app.services.digest import Candidate
from app.tasks import morning_brief

SINCE, UNTIL = datetime(2026, 12, 18, 12), datetime(2026, 12, 21, 12)
NY = ZoneInfo("America/New_York")
SEVEN = time(7, 0)


class _FakeDB:
    """Answers queries in order, compiling each for Postgres so a malformed one fails."""

    def __init__(self, *results):
        self.results = list(results)
        self.sql = []

    async def execute(self, stmt):
        self.sql.append(str(stmt.compile(dialect=postgresql.dialect())))
        rows = self.results.pop(0)
        return SimpleNamespace(all=lambda: rows)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _story(**over):
    return {
        "ticker": "NVDA", "company_name": "NVIDIA", "headline": "Export curbs widened",
        "channel_count": 4, "hours_to_spread": 6.0, "first_seen": datetime(2026, 12, 21, 3, 30),
        "price": {"since_pct": 4.0, "since_excess_pct": 3.2},
        "first_source": {"type": "podcast"},
        "members": [{"channel": "CNBC", "context": "New curbs announced."}, {"channel": "X", "context": None}],
        **over,
    }


def _trade(ticker="XYZ", value=200_000, is_purchase=True, owner="Jane Doe", role="CEO"):
    return SimpleNamespace(
        ticker=ticker, company_name=ticker, owner_name=owner, owner_role=role,
        is_purchase=is_purchase, value=value, latest=date(2026, 12, 18),
    )


def _candidate(ticker="NVDA", kind="story", score=50, **over):
    return Candidate(kind=kind, ticker=ticker, company=None, title=f"{ticker} news", score=score,
                     **{"details": ["First.", "Second.", "Third."], "numbers": ["4 outlets"], **over})


# --- candidates -----------------------------------------------------------------


def test_story_numbers():
    c = digest.story_candidate(_story(), 0.6, watched=False)
    assert c.numbers == ["4 outlets", "reached 3 within 6h", "stock +3.2% vs SPY since it broke", "novelty high"]
    assert c.details == ["(CNBC) New curbs announced."]


def test_story_omits_numbers_it_does_not_have():
    c = digest.story_candidate(_story(channel_count=1, hours_to_spread=None, price=None), None, watched=False)
    assert c.numbers == ["1 outlet"]


def test_label_changes_collapse_to_the_net_move():
    def change(ticker, old, new):
        return (ticker, None, {"from": old, "to": new, "avg_sentiment": -25}, 5, None)

    out = digest.label_candidates([
        change("AMD", "positive", "building"), change("TSLA", "mixed", "fading"),
        change("AMD", "building", "fading"), change("TSLA", "fading", "mixed"),
    ])
    assert [(c.ticker, c.numbers[0]) for c in out] == [("AMD", "positive → fading")]


def test_insider_trades_combine_per_company_and_need_to_clear_the_bar():
    rows = [
        _trade(value=60_000), _trade(value=70_000, owner="John Roe"),
        _trade("BIG", 4_000_000, is_purchase=False),        # below the selling bar
        _trade("WATCH", 1_500_000, is_purchase=False),      # clears the watchlist one
    ]
    out = {c.ticker: c for c in digest.insider_candidates(rows, {"WATCH"})}
    assert set(out) == {"XYZ", "WATCH"}
    assert out["XYZ"].title == "2 insiders bought $130.0K of XYZ"


def test_filings_need_the_watchlist_or_a_guidance_change():
    def build(ticker, guidance=None):
        meta = {"ticker": ticker, "guidance_direction": guidance, "period": "Q3 2026", "revenue": 81.6e9, "revenue_yoy_pct": 12.0}
        return digest.filing_candidate("10-Q", "Co", meta, {"AAPL"})

    assert build("AAPL").numbers == ["10-Q Q3 2026", "revenue $81.6B (+12% YoY)"]
    assert build("KO") is None and build("KO", "maintained") is None
    assert build("KO", "lowered") is not None
    assert digest.filing_candidate("10-Q", "Co", {}, set()) is None


def test_selection_ranks_and_caps():
    many = [_candidate(f"S{i}", score=i) for i in range(20)]
    assert [c.score for c in digest.select_candidates(many)] == [19, 18, 17, 16, 15, 14, 13, 12]
    assert len(digest.select_candidates([_candidate("NVDA", score=i) for i in range(5)])) == 2
    assert len(digest.select_candidates([_candidate(f"F{i}", kind="filing") for i in range(6)])) == 3


# --- gathering ------------------------------------------------------------------


def test_gather_covers_every_kind(monkeypatch):
    spreading, own_report = uuid.UUID(int=1), uuid.UUID(int=2)

    async def cards(db, ids, member_limit):
        assert set(ids) == {spreading, own_report}
        return {spreading: _story(), own_report: _story(channel_count=1, first_source={"type": "10-Q"})}

    monkeypatch.setattr(digest, "load_story_cards", cards)
    db = _FakeDB(
        [("NVDA",)],
        [(spreading,)],
        [(spreading,), (own_report,)],
        [(spreading, 0.6)],
        [("NVDA", "NVIDIA", {"from": "positive", "to": "mixed", "avg_sentiment": 5}, 9, 0.2)],
        [_trade()],
        [("10-Q", "NVIDIA", {"ticker": "NVDA"}), ("10-K", "Other", None)],
    )
    out = asyncio.run(digest.gather_candidates(db, SINCE, UNTIL))
    assert [c.kind for c in out] == ["story", "label", "insider", "filing"]
    assert db.results == []


def test_no_brief_when_nothing_is_notable(monkeypatch):
    async def must_not_write(candidates):
        raise AssertionError("no model call for an empty brief")

    monkeypatch.setattr(digest, "write_cards", must_not_write)
    db = _FakeDB([], [], [], [], [])
    assert asyncio.run(digest.build_brief(db, date(2026, 12, 21), SINCE, UNTIL)) is None
    assert db.results == []


# --- writing --------------------------------------------------------------------


def _mock_model(monkeypatch, content):
    prompts = []

    async def create(client, **kwargs):
        prompts.append(kwargs["messages"][0]["content"])
        if isinstance(content, Exception):
            raise content
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    monkeypatch.setattr(settings, "openai_api_key", "test")
    monkeypatch.setattr(digest, "_create_with_retry", create)
    return prompts


def _card_json(number, **over):
    return {"id": number, "headline": "H", "lede": "L", "takeaways": ["a", "b", "c"], "why": "W", **over}


def test_model_writes_the_prose_and_skipped_items_fall_back(monkeypatch):
    prompts = _mock_model(monkeypatch, json.dumps({"cards": [_card_json(1), _card_json(2, lede=""), _card_json(9)]}))
    monkeypatch.setattr(settings, "app_base_url", "https://murmur.test/")
    first, second = asyncio.run(digest.write_cards([_candidate(), _candidate("BRK/B")]))
    assert (first.headline, first.takeaways, first.why, first.numbers) == ("H", ["a", "b"], "W", ["4 outlets"])
    assert (second.headline, second.lede, second.takeaways) == ("BRK/B news", "First.", ["Second.", "Third."])
    assert (first.url, second.url) == ("https://murmur.test/stocks/NVDA", "https://murmur.test/stocks/BRK%2FB")
    assert "ITEM 2 [story] BRK/B" in prompts[0] and "Measured: 4 outlets" in prompts[0]


@pytest.mark.parametrize("answer", ["not json", "[]", '{"cards": null}', None, RuntimeError("down")])
def test_unusable_model_answer_still_produces_cards(monkeypatch, answer):
    _mock_model(monkeypatch, answer)
    assert asyncio.run(digest.write_cards([_candidate()]))[0].headline == "NVDA news"


def test_no_model_call_without_a_key(monkeypatch):
    prompts = _mock_model(monkeypatch, "{}")
    monkeypatch.setattr(settings, "openai_api_key", "")
    assert asyncio.run(digest.write_cards([_candidate()]))[0].lede == "First."
    assert prompts == []


def test_rendering_escapes_source_text(monkeypatch):
    _mock_model(monkeypatch, json.dumps({"cards": [_card_json(1, headline="<script>x</script>")]}))
    cards = asyncio.run(digest.write_cards([_candidate()]))
    html = digest.render_html(date(2026, 12, 21), cards)
    text = digest.render_text(date(2026, 12, 21), cards)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert cards[0].url in html and cards[0].url in text
    assert "Why it matters: W (4 outlets)" in text


# --- email ----------------------------------------------------------------------


@pytest.fixture
def mail(monkeypatch):
    for name, value in {
        "email_provider": "resend", "email_from": "a@murmur.test", "email_to": "b@murmur.test, c@murmur.test",
        "resend_api_key": "key", "smtp_host": "", "smtp_port": 587, "smtp_username": "", "smtp_password": "",
    }.items():
        monkeypatch.setattr(settings, name, value)
    return monkeypatch


def _mock_resend(monkeypatch, status):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, text="nope" if status >= 400 else "{}")

    real = httpx.AsyncClient
    monkeypatch.setattr(email.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return requests


def test_resend_request(mail):
    requests = _mock_resend(mail, 200)
    asyncio.run(email.send_email("Sub\nject", "<p>h</p>", "t", "key-1"))
    body = json.loads(requests[0].content)
    assert body["to"] == ["b@murmur.test", "c@murmur.test"] and body["subject"] == "Sub ject"
    assert requests[0].headers["Idempotency-Key"] == "key-1"


def test_resend_rejection_raises(mail):
    _mock_resend(mail, 422)
    with pytest.raises(RuntimeError, match="422"):
        asyncio.run(email.send_email("s", "h", "t"))


@pytest.mark.parametrize("port, steps", [(587, ["SMTP", "starttls", "login", "send"]), (465, ["SMTP_SSL", "login", "send"])])
def test_smtp_always_uses_tls(mail, port, steps):
    seen = []

    class Server:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context):
            seen.append("starttls")

        def login(self, user, password):
            seen.append("login")

        def send_message(self, message):
            seen.append("send")
            assert message.get_body(("html",)).get_content().strip() == "<p>h</p>"

    for name in ("SMTP", "SMTP_SSL"):
        mail.setattr(email.smtplib, name, lambda *a, _name=name, **kw: seen.append(_name) or Server())
    for name, value in {"email_provider": "smtp", "smtp_host": "mail.test", "smtp_port": port, "smtp_username": "u"}.items():
        mail.setattr(settings, name, value)
    asyncio.run(email.send_email("s", "<p>h</p>", "t"))
    assert seen == steps


def test_missing_settings_are_named(mail):
    assert email.missing_settings() == []
    mail.setattr(settings, "resend_api_key", "")
    assert email.missing_settings() == ["RESEND_API_KEY"]
    mail.setattr(settings, "email_provider", "")
    with pytest.raises(email.EmailNotConfigured, match="EMAIL_PROVIDER"):
        asyncio.run(email.send_email("s", "h", "t"))


# --- schedule -------------------------------------------------------------------


@pytest.mark.parametrize(
    "now, following, previous",
    [
        # Monday before, at and after the send time
        (datetime(2026, 12, 21, 6, 59), datetime(2026, 12, 21, 7), datetime(2026, 12, 18, 7)),
        (datetime(2026, 12, 21, 7, 0), datetime(2026, 12, 22, 7), datetime(2026, 12, 18, 7)),
        (datetime(2026, 12, 21, 7, 1), datetime(2026, 12, 22, 7), datetime(2026, 12, 21, 7)),
        # Friday after sending, and Saturday
        (datetime(2026, 12, 18, 8, 0), datetime(2026, 12, 21, 7), datetime(2026, 12, 18, 7)),
        (datetime(2026, 12, 19, 8, 0), datetime(2026, 12, 21, 7), datetime(2026, 12, 18, 7)),
    ],
)
def test_send_times_skip_weekends(now, following, previous):
    now = now.replace(tzinfo=NY)
    assert morning_brief.next_send(now, SEVEN).replace(tzinfo=None) == following
    assert morning_brief.previous_send(now, SEVEN).replace(tzinfo=None) == previous


def _run_brief(monkeypatch, brief, failures=0):
    windows, sent = [], []

    async def build(db, day, since, until):
        windows.append((day, since, until))
        return brief

    async def send(subject, html, text, key=None):
        sent.append(key)
        if len(sent) <= failures:
            raise RuntimeError("provider down")

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(morning_brief, "AsyncSessionLocal", _FakeDB)
    monkeypatch.setattr(morning_brief, "build_brief", build)
    monkeypatch.setattr(morning_brief, "send_email", send)
    monkeypatch.setattr(morning_brief.asyncio, "sleep", no_wait)
    result = asyncio.run(morning_brief.run_morning_brief(datetime(2026, 12, 21, 7, tzinfo=NY), SEVEN))
    return result, windows, sent


BRIEF = digest.Brief(subject="s", html="h", text="t", cards=[None])


def test_monday_brief_covers_the_weekend_in_utc(monkeypatch):
    result, windows, sent = _run_brief(monkeypatch, BRIEF)
    assert result == {"sent": True, "cards": 1}
    assert windows == [(date(2026, 12, 21), SINCE, UNTIL)]
    assert sent == ["murmur-morning-brief-2026-12-21"]


def test_nothing_notable_sends_nothing(monkeypatch):
    result, _, sent = _run_brief(monkeypatch, None)
    assert result["sent"] is False and sent == []


def test_failed_send_retries_the_same_brief(monkeypatch):
    result, windows, sent = _run_brief(monkeypatch, BRIEF, failures=2)
    assert result["sent"] and len(windows) == 1
    assert sent == ["murmur-morning-brief-2026-12-21"] * 3


def test_schedule_does_not_start_without_email_settings(mail):
    mail.setattr(settings, "email_provider", "")
    asyncio.run(asyncio.wait_for(morning_brief.run_schedule(), timeout=1))
