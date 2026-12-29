import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.data.sp500 import find_company
from app.data.starter_feeds import GENERAL_FEEDS, STARTER_SECTORS
from app.database import get_db
from app.models.models import PodcastFeed, Stock, WatchlistItem
from app.routers import onboarding as onboarding_router
from app.services import onboarding
from app.services.onboarding import apply_plan, build_plan
from app.tasks import onboarding_backfill as backfill


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return iter(self._rows)


class _FakeDB:
    """Answers apply_plan's three selects by the table each one reads."""

    def __init__(self, watched=(), stocks=(), feed_urls=(), commit_error=None):
        self._rows = {
            "watchlist_items": list(watched),
            "stocks": list(stocks),
            "podcast_feeds": list(feed_urls),
        }
        self._commit_error = commit_error
        self.added = []
        self.commits = 0
        self.rolled_back = False

    async def execute(self, query):
        return _Result(self._rows[query.get_final_froms()[0].name])

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        if self._commit_error:
            raise self._commit_error
        self.commits += 1

    async def rollback(self):
        self.rolled_back = True

    def added_of(self, model):
        return [r for r in self.added if isinstance(r, model)]


@pytest.fixture
def lookups(monkeypatch):
    """Replace the Yahoo lookup; records which tickers were checked."""
    checked = []

    async def fake(tickers):
        checked.extend(tickers)
        return {t: {"verdict": "unknown" if t == "ZZZZ" else "ok"} for t in tickers}

    monkeypatch.setattr(onboarding, "resolve_symbols", fake)
    return checked


# --- starter data ---

def test_starter_tickers_are_constituents_of_their_sector():
    for sector, starter in STARTER_SECTORS.items():
        assert starter["tickers"] and starter["feeds"], sector
        for ticker in starter["tickers"]:
            company = find_company(ticker)
            assert company is not None and company["sector"] == sector, ticker


def test_starter_feeds_fit_the_table_and_are_consistent():
    label_by_url = {}
    for feed in GENERAL_FEEDS + [f for s in STARTER_SECTORS.values() for f in s["feeds"]]:
        assert feed["url"].startswith("https://")
        assert feed["source_type"] in ("youtube", "podcast")
        assert len(feed["label"]) <= 200
        # Episodes are matched to a feed by label, so one URL must mean one label.
        assert label_by_url.setdefault(feed["url"], feed["label"]) == feed["label"]
    assert len(set(label_by_url.values())) == len(label_by_url)


# --- build_plan ---

def test_sector_brings_its_tickers_and_shows():
    plan = build_plan([" health care "], [])
    assert plan.sectors == ["Health Care"]
    assert plan.tickers == STARTER_SECTORS["Health Care"]["tickers"]
    assert plan.feeds == GENERAL_FEEDS + STARTER_SECTORS["Health Care"]["feeds"]


def test_ticker_brings_its_sector_shows_but_not_other_tickers():
    plan = build_plan([], ["$nvda"])
    assert plan.sectors == []
    assert plan.tickers == ["NVDA"]
    assert plan.feeds == GENERAL_FEEDS + STARTER_SECTORS["Information Technology"]["feeds"]


def test_ticker_outside_the_sp500_gets_general_shows():
    assert build_plan([], ["ZZZZ"]).feeds == GENERAL_FEEDS


def test_overlapping_picks_are_deduped():
    plan = build_plan(["Energy", "Utilities", "energy"], ["XOM", "xom"])
    assert plan.sectors == ["Energy", "Utilities"]
    assert plan.tickers.count("XOM") == 1
    urls = [f["url"] for f in plan.feeds]
    assert len(urls) == len(set(urls))  # Energy Gang is in both sectors


@pytest.mark.parametrize(
    "sectors, tickers, message",
    [
        ([], [], "at least one"),
        (["Crypto"], [], "Unknown sector: Crypto"),
        ([], [""], "Invalid ticker"),
        ([], ["NOT A TICKER"], "Invalid ticker"),
        ([], ["ABCDEFGHIJK"], "Invalid ticker"),  # column holds 10
    ],
)
def test_bad_picks_are_rejected(sectors, tickers, message):
    with pytest.raises(ValueError, match=message):
        build_plan(sectors, tickers)


# --- apply_plan ---

def test_apply_adds_watchlist_stocks_and_feeds(lookups):
    db = _FakeDB()
    plan = build_plan(["Energy"], [])
    result = asyncio.run(apply_plan(db, plan))

    assert [w.ticker for w in db.added_of(WatchlistItem)] == plan.tickers
    exxon = next(s for s in db.added_of(Stock) if s.ticker == "XOM")
    assert (exxon.company_name, exxon.sector) == ("ExxonMobil", "Energy")
    assert [f.url for f in db.added_of(PodcastFeed)] == [f["url"] for f in plan.feeds]
    assert all(f.id for f in result.feeds_added)
    assert db.commits == 1
    assert lookups == []  # constituents need no symbol check


def test_apply_skips_what_is_already_there(lookups):
    plan = build_plan([], ["XOM", "CVX"])
    known = GENERAL_FEEDS[0]
    db = _FakeDB(watched=["XOM"], stocks=[Stock(ticker="CVX")], feed_urls=[known["url"]])
    result = asyncio.run(apply_plan(db, plan))

    assert result.tickers_existing == ["XOM"]
    assert result.tickers_added == ["CVX"]
    assert db.added_of(Stock) == []
    assert result.feeds_existing == [known["label"]]
    assert known["url"] not in [f.url for f in result.feeds_added]


def test_apply_checks_other_symbols_and_flags_unresolved(lookups):
    db = _FakeDB(stocks=[Stock(ticker="OLDX", symbol_status="mismatch")])
    result = asyncio.run(apply_plan(db, build_plan([], ["ZZZZ", "PLTX", "OLDX", "NVDA"])))

    assert lookups == ["ZZZZ", "PLTX"]  # OLDX already has a verdict
    assert result.tickers_added == ["ZZZZ", "PLTX", "OLDX", "NVDA"]  # still added
    assert result.tickers_unresolved == ["ZZZZ", "OLDX"]
    assert {s.ticker: s.symbol_status for s in db.added_of(Stock)} == {
        "ZZZZ": "unknown", "PLTX": "ok", "NVDA": None,
    }


# --- backfill ---

def test_backfill_continues_past_failures_and_counts_steps(monkeypatch):
    scans, polls = [], []

    async def fake_scan(ticker, since):
        scans.append((ticker, since))
        if ticker == "CVX":
            raise RuntimeError("SEC down")
        return ["a", "b"]

    async def fake_poll(feed_id, since, max_new):
        polls.append((feed_id, max_new))
        assert datetime.utcnow() - since < timedelta(days=backfill.FEED_LOOKBACK_DAYS, minutes=1)
        return ["c"]

    monkeypatch.setattr(backfill, "scan_ticker", fake_scan)
    monkeypatch.setattr(backfill, "poll_feed", fake_poll)

    job = backfill.create_job(3)
    asyncio.run(backfill.run_backfill(job, ["XOM", "CVX"], [("id1", "Odd Lots")]))

    since = backfill.recent_window_since(backfill.FILING_LOOKBACK_DAYS)
    assert scans == [("XOM", since), ("CVX", since)]
    assert polls == [("id1", backfill.FEED_MAX_EPISODES)]
    assert (job.status, job.steps_done, job.sources_created) == ("completed", 3, 3)
    assert job.failed_steps == ["CVX filings"]
    assert job.current_step is None


def test_old_jobs_are_dropped():
    first = backfill.create_job(1)
    for _ in range(backfill._MAX_JOBS):
        last = backfill.create_job(1)
    assert backfill.get_job(first.id) is None
    assert backfill.get_job(last.id) is last


# --- endpoints ---

@pytest.fixture
def api(monkeypatch, lookups):
    """The onboarding router on its own app, with a fake DB and no real ingestion."""
    calls = []

    async def fake_scan(ticker, since):
        calls.append(ticker)
        return ["s"]

    async def fake_poll(feed_id, since, max_new):
        calls.append(feed_id)
        return []

    monkeypatch.setattr(backfill, "scan_ticker", fake_scan)
    monkeypatch.setattr(backfill, "poll_feed", fake_poll)
    monkeypatch.setattr(settings, "openai_api_key", "test")

    app = FastAPI()
    app.include_router(onboarding_router.router, prefix="/api")

    def client(db):
        app.dependency_overrides[get_db] = lambda: db
        return TestClient(app)

    client.calls = calls
    return client


def test_options_lists_every_sector(api):
    body = api(_FakeDB()).get("/api/onboarding/options").json()
    assert [s["name"] for s in body["sectors"]] == list(STARTER_SECTORS)
    assert body["general_feeds"] == GENERAL_FEEDS


def test_post_sets_up_and_reports_progress(api):
    client = api(_FakeDB())
    response = client.post("/api/onboarding", json={"tickers": ["NVDA", "ZZZZ"]})
    assert response.status_code == 201
    body = response.json()
    assert body["tickers_added"] == ["NVDA", "ZZZZ"]
    assert body["tickers_unresolved"] == ["ZZZZ"]
    assert body["backfill"]["status"] == "running"

    # ZZZZ has no SEC scan: the scanner only covers the S&P 500.
    expected_steps = 1 + len(body["feeds_added"])
    assert body["backfill"]["steps_total"] == expected_steps
    assert len(api.calls) == expected_steps and api.calls[0] == "NVDA"

    progress = client.get(f"/api/onboarding/backfill/{body['backfill']['job_id']}").json()
    assert (progress["status"], progress["steps_done"]) == ("completed", expected_steps)
    assert progress["sources_created"] == 1


def test_post_without_openai_key_skips_backfill(api, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    body = api(_FakeDB()).post("/api/onboarding", json={"tickers": ["NVDA"]}).json()
    assert body["tickers_added"] == ["NVDA"]
    assert body["backfill"]["status"] == "skipped"
    assert api.calls == []


def test_repeat_post_backfills_nothing(api):
    plan = build_plan([], ["NVDA"])
    db = _FakeDB(watched=plan.tickers, feed_urls=[f["url"] for f in plan.feeds])
    body = api(db).post("/api/onboarding", json={"tickers": ["NVDA"]}).json()
    assert body["tickers_existing"] == ["NVDA"]
    assert body["backfill"]["status"] == "skipped"
    assert api.calls == []


def test_error_responses(api):
    client = api(_FakeDB())
    assert client.post("/api/onboarding", json={}).status_code == 400
    assert client.post("/api/onboarding", json={"sectors": ["Crypto"]}).status_code == 400
    assert client.post("/api/onboarding", json={"tickers": ["A"] * 21}).status_code == 422
    assert client.get("/api/onboarding/backfill/nope").status_code == 404

    racing = _FakeDB(commit_error=IntegrityError("insert", {}, Exception("duplicate")))
    assert api(racing).post("/api/onboarding", json={"tickers": ["NVDA"]}).status_code == 409
    assert racing.rolled_back
    assert api.calls == []
