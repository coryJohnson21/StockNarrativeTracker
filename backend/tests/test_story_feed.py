import asyncio
import uuid
from collections import namedtuple
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.database import get_db
from app.routers import stories as stories_router
from app.services.stories import (
    FEED_COMMENTARY_WEIGHT,
    get_story_feed,
    importance,
    list_sources,
    pick_takeaways,
    spread_metrics,
)

NOW = datetime(2026, 11, 12, 12, 0)


def _member(context, channel="CNBC", url=None, title="Episode", at=NOW):
    return {"context": context, "channel": channel, "url": url, "title": title, "type": "podcast", "mentioned_at": at}


# --- spread hours ---------------------------------------------------------------


def test_spread_hours_runs_to_the_last_new_outlet():
    hours = lambda h: NOW + timedelta(hours=h)
    s = spread_metrics([(hours(0), "a"), (hours(2), "b"), (hours(6), "c"), (hours(9), "d"), (hours(40), "a")])
    assert s["channel_count"] == 4
    assert s["spread_hours"] == 9.0  # not 40: that was an outlet already counted
    assert s["hours_to_spread"] == 6.0


def test_spread_hours_is_none_for_one_outlet():
    assert spread_metrics([(NOW, "a"), (NOW + timedelta(hours=5), "a")])["spread_hours"] is None


# --- takeaways --------------------------------------------------------------------


def test_takeaways_skip_what_the_headline_already_says():
    members = [
        _member("CEO steps down amid scandal."),
        _member("The board named the finance chief as interim leader.", "Bloomberg"),
        _member("Shares dropped 8% in after-hours trading.", "Squawk Pod"),
        _member("Analysts expect a long search.", "The Compound"),
    ]
    assert pick_takeaways("CEO steps down amid scandal", members) == [
        "The board named the finance chief as interim leader.",
        "Shares dropped 8% in after-hours trading.",
    ]


def test_takeaways_skip_near_duplicates_and_prefer_another_outlet():
    members = [
        _member("Data center revenue rose 40% from a year ago.", "CNBC"),
        _member("Data center revenue rose 40% from last year.", "Bloomberg"),
        _member("Margins narrowed on higher memory costs.", "CNBC"),
        _member("Management raised its full-year outlook.", "Squawk Pod"),
    ]
    assert pick_takeaways("Earnings beat estimates", members) == [
        "Data center revenue rose 40% from a year ago.",
        "Management raised its full-year outlook.",
    ]


def test_takeaways_fall_back_to_the_same_outlet_and_may_be_short():
    same = [_member("Orders doubled in Europe."), _member("Margins narrowed on memory costs.")]
    assert len(pick_takeaways("Earnings beat", same)) == 2
    assert pick_takeaways("Earnings beat", [_member("Orders doubled in Europe."), _member(None), _member("  ")]) == [
        "Orders doubled in Europe."
    ]


# --- sources ----------------------------------------------------------------------


def test_sources_are_distinct_and_earliest_first():
    members = [
        _member("a", "CNBC", url="https://x/1"),
        _member("b", "CNBC", url="https://x/1"),
        _member("c", "Upload", title="One"),
        _member("d", "Upload", title="Two"),
    ]
    out = list_sources(members)
    assert [(s["channel"], s["url"], s["title"]) for s in out] == [
        ("CNBC", "https://x/1", "Episode"), ("Upload", None, "One"), ("Upload", None, "Two"),
    ]
    assert "context" not in out[0]
    assert len(list_sources(members, limit=2)) == 2


# --- importance -------------------------------------------------------------------


def _card(**over):
    return {
        "kind": "event", "first_seen": NOW - timedelta(hours=12), "hours_to_spread": 6.0,
        "price": {"since_excess_pct": 2.0}, "novelty": 0.5, **over,
    }


@pytest.mark.parametrize(
    "weaker",
    [
        {"hours_to_spread": 60.0},
        {"hours_to_spread": None},
        {"price": {"since_excess_pct": 0.5}},
        {"price": None},
        {"novelty": 0.1},
        {"novelty": None},
        {"first_seen": NOW - timedelta(days=6)},
        {"kind": "commentary"},
    ],
)
def test_importance_drops_when_any_part_is_weaker(weaker):
    assert importance(_card(**weaker), 4, NOW) < importance(_card(), 4, NOW)


def test_importance_counts_outlets_and_ignores_price_direction():
    assert importance(_card(), 5, NOW) > importance(_card(), 2, NOW)
    assert importance(_card(price={"since_excess_pct": -2.0}), 3, NOW) == importance(_card(), 3, NOW)


def test_importance_is_bounded():
    best = _card(first_seen=NOW, hours_to_spread=0.0, price={"since_excess_pct": 80.0}, novelty=1.0)
    assert importance(best, 50, NOW) == 100.0
    assert importance({**best, "kind": "commentary"}, 50, NOW) == pytest.approx(100 * FEED_COMMENTARY_WEIGHT)
    worst = _card(first_seen=NOW - timedelta(days=365), hours_to_spread=None, price=None, novelty=None)
    assert importance(worst, 1, NOW) == 0.0


# --- the feed ---------------------------------------------------------------------


class _DB:
    """Answers each execute() with the next canned result, recording the statements."""

    def __init__(self, *results):
        self.results = list(results)
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        value = self.results.pop(0)
        return SimpleNamespace(all=lambda: value, scalar_one_or_none=lambda: value)


def _sql(stmt):
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()


# load_story_cards reads most columns by position and the speaker by name.
_Member = namedtuple("_Member", "story_id at sentiment context source_id title channel type url novelty "
                     "speaker_name speaker_role speaker_company is_executive_remark", defaults=(None, None, None, False))


def _feed_db():
    big, small = uuid.uuid4(), uuid.uuid4()
    nvda, acme, spy = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def story(sid, stock_id, headline):
        return SimpleNamespace(id=sid, stock_id=stock_id, headline=headline, kind="event")

    def row(sid, hours_ago, context, channel, novelty):
        return _Member(sid, NOW - timedelta(hours=hours_ago), 40.0, context, uuid.uuid4(), "Ep", channel, "podcast",
                       f"https://x/{channel}", novelty)

    closes = [(date(2026, 11, 10), 100.0, 500.0), (date(2026, 11, 11), 110.0, 505.0)]
    db = _DB(
        [(small, 1), (big, 3)],
        [(story(small, acme, "New factory opens"), "ACME", "Acme", "ok"),
         (story(big, nvda, "Earnings beat estimates"), "NVDA", "NVIDIA", "ok")],
        [row(big, 30, "Data center sales rose 40%.", "CNBC", None),
         row(big, 27, "Guidance went up for next quarter.", "Bloomberg", 0.8),
         row(big, 24, "Data center sales rose 40%.", "Squawk Pod", 0.0),
         row(small, 20, "The plant employs 300 people.", "CNBC", 0.4)],
        spy,
        [r for d, stock, bench in closes for r in ((nvda, d, stock), (spy, d, bench))],
    )
    return db


def test_feed_ranks_across_stocks_with_every_field():
    db = _feed_db()
    out = asyncio.run(get_story_feed(db, days=3, limit=20, now=NOW))
    assert out["window_days"] == 3
    assert [s["ticker"] for s in out["stories"]] == ["NVDA", "ACME"]
    top, other = out["stories"]
    assert top["headline"] == "Earnings beat estimates"
    assert top["takeaways"] == ["Data center sales rose 40%.", "Guidance went up for next quarter."]
    assert [s["channel"] for s in top["sources"]] == ["CNBC", "Bloomberg", "Squawk Pod"]
    assert (top["channel_count"], top["spread_hours"], top["novelty"]) == (3, 6.0, 0.8)
    assert top["price"]["since_excess_pct"] == pytest.approx(9.0)  # +10% against SPY's +1%
    assert "members" not in top
    assert other["price"] is None and other["spread_hours"] is None
    assert top["importance"] > other["importance"]


def test_feed_limit_applies_after_ranking():
    out = asyncio.run(get_story_feed(_feed_db(), limit=1, now=NOW))
    assert [s["ticker"] for s in out["stories"]] == ["NVDA"]


def test_feed_queries_window_excluded_sources_and_price_range():
    db = _feed_db()
    asyncio.run(get_story_feed(db, days=3, now=NOW))
    pool = _sql(db.statements[0])
    assert "not in" in pool and "'reddit'" in pool
    assert "'2026-11-09 12:00:00'" in pool
    # First mention 11/11 06:00, so nothing before 11/06 can be a base close.
    assert "'2026-11-06'" in _sql(db.statements[-1])


def test_feed_empty():
    assert asyncio.run(get_story_feed(_DB([]), now=NOW)) == {"window_days": 3, "stories": []}


# --- endpoint ---------------------------------------------------------------------


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(stories_router.router, prefix="/api")

    async def _db():
        yield _DB([])

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


def test_endpoint_defaults(client):
    r = client.get("/api/stories/feed")
    assert r.status_code == 200
    assert r.json() == {"window_days": 3, "stories": []}


@pytest.mark.parametrize("query", ["days=0", "days=31", "limit=0", "limit=51"])
def test_endpoint_rejects_out_of_range(client, query):
    assert client.get(f"/api/stories/feed?{query}").status_code == 422


def test_route_is_mounted():
    from app.main import app

    assert "/api/stories/feed" in {r.path for r in app.routes}
