import asyncio
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.models.models import CompanyExecutive, PodcastFeed, Source, Stock, StockMention, WatchlistItem
from app.services import executives, market_data, podcast
from app.services.executives import clean_name, features_executive, pick_executives, same_person, search_term
from app.tasks import exec_appearances as task

NOW = datetime(2026, 12, 21, 12)
NVDA = SimpleNamespace(ticker="NVDA", company_name="NVIDIA Corporation")


@compiles(JSONB, "sqlite")
def _jsonb(*_, **__):
    return "JSON"


@compiles(Vector, "sqlite")
def _vector(*_, **__):
    return "BLOB"


# --- names -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Mr. Timothy D. Cook", "Timothy Cook"),
        ("Dr. Lisa T. Su Ph.D.", "Lisa Su"),
        ("Mr. Jen-Hsun  Huang", "Jen-Hsun Huang"),
        ("John Smith, CPA", "John Smith"),
        ("Huang", None),
        ("", None),
    ],
)
def test_clean_name(raw, expected):
    assert clean_name(raw) == expected


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ("Jen-Hsun Huang", "Jensen Huang", True),
        ("Timothy Cook", "Tim Cook", True),
        ("William Smith", "Bill Smith", True),
        ("Jensen Huang", "Lori Huang", False),
        ("Tim Cook", "Tim Scott", False),
    ],
)
def test_same_person(a, b, expected):
    assert same_person(a, b) is expected


def test_pick_executives_ranks_filters_and_prefers_the_spoken_name():
    officers = [
        {"name": "Ms. Colette M. Kress", "title": "Executive VP & CFO"},
        {"name": "Mr. Jen-Hsun  Huang", "title": "Co-Founder, CEO, President & Director"},
        {"name": "Mr. Some One", "title": "Vice President of Sales"},
        {"name": "Mr. No Title", "title": None},
    ]
    speakers = [("Jensen Huang", "CEO"), ("Chris Malachowsky", "Co-founder")]
    assert pick_executives(officers, speakers) == [
        ("Jensen Huang", "Co-Founder, CEO, President & Director"),
        ("Colette Kress", "Executive VP & CFO"),
        ("Chris Malachowsky", "Co-founder"),
    ]


def test_search_term_uses_the_name_people_say():
    assert search_term("Sundar Pichai", SimpleNamespace(company_name="Alphabet Inc.")) == "google Pichai"
    assert search_term("Sundar Pichai", SimpleNamespace(company_name=None)) == "Sundar Pichai"


# --- guest or topic? -----------------------------------------------------------------


def _listing(title, description="NVIDIA and AI chips.", show="Some Show"):
    return {"title": title, "description": description, "show": show}


@pytest.mark.parametrize(
    "listing",
    [
        _listing("Jensen Huang"),
        _listing("#494 \u2013 Jensen Huang: The AI Revolution"),
        _listing("NVIDIA CEO Jensen Huang"),
        _listing("Jensen Huang, Founder and CEO of NVIDIA"),
        _listing("The future of compute | Jensen Huang"),
        _listing("A Conversation with NVIDIA founder and CEO Jensen Huang"),
        _listing("AI factories", "This week we are joined by Jen-Hsun Huang of NVIDIA."),
        _listing("AI factories", "<p>Jensen Huang, CEO of NVIDIA, joins the show.</p>"),
    ],
)
def test_guest_listings_match(listing):
    assert features_executive(listing, "Jensen Huang", NVDA)


@pytest.mark.parametrize(
    "listing",
    [
        _listing("Jensen Huang says demand is insane"),
        _listing("Jensen Huang's big bet"),
        _listing("Is NVIDIA overvalued?", "We discuss Jensen Huang and his keynote with analyst Dan Ives."),
        _listing("What's wrong with Jensen Huang"),
        _listing("Lori Huang: NVIDIA philanthropy"),
        _listing("Jensen Huang", "A local pastor.", "Sunday Sermons"),  # namesake: no company
        _listing("NVIDIA earnings"),
    ],
)
def test_other_listings_do_not_match(listing):
    assert not features_executive(listing, "Jensen Huang", NVDA)


# --- fetching ------------------------------------------------------------------------


def test_search_episodes_parses_and_drops_unusable(monkeypatch):
    good = {
        "episodeUrl": "https://a/1.mp3", "trackName": "T", "collectionName": "S", "feedUrl": "https://a/rss",
        "releaseDate": "2026-12-18T10:00:00Z", "trackTimeMillis": 3_600_000, "description": "D",
    }
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"results": [good, {**good, "episodeUrl": None}, {"episodeUrl": "x"}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(podcast.httpx, "AsyncClient", lambda **_: real(transport=httpx.MockTransport(handler)))
    assert asyncio.run(podcast.search_episodes("nvidia Huang")) == [
        {
            "url": "https://a/1.mp3", "title": "T", "show": "S", "feed_url": "https://a/rss", "description": "D",
            "published_at": datetime(2026, 12, 18, 10), "duration_seconds": 3600,
        }
    ]
    assert seen["entity"] == "podcastEpisode" and seen["term"] == "nvidia Huang"


def test_fetch_company_officers(monkeypatch):
    async def summary(_ticker, _modules):
        return {
            "price": {"longName": "NVIDIA Corporation"},
            "assetProfile": {"companyOfficers": [{"name": "Mr. A B", "title": "CEO"}, {"title": "CFO"}]},
        }

    monkeypatch.setattr(market_data, "_fetch_quote_summary", summary)
    assert asyncio.run(market_data.fetch_company_officers("NVDA")) == {
        "company_name": "NVIDIA Corporation",
        "officers": [{"name": "Mr. A B", "title": "CEO"}],
    }


# --- the scan, against a real (SQLite) database -----------------------------------------


class _AsyncSession:
    """The few AsyncSession methods the scan uses, over a sync session."""

    def __init__(self, session):
        self._s = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self._s.rollback()

    def add(self, obj):
        self._s.add(obj)

    async def execute(self, statement):
        return self._s.execute(statement)

    async def commit(self):
        self._s.commit()

    async def rollback(self):
        self._s.rollback()

    async def delete(self, obj):
        self._s.delete(obj)


@pytest.fixture
def world(monkeypatch):
    """A watchlist of NVDA, with the network and processing faked."""
    engine = sa.create_engine("sqlite://")
    for model in (Stock, WatchlistItem, PodcastFeed, Source, StockMention, CompanyExecutive):
        # Without indexes/foreign keys to tables this test doesn't need.
        model.__table__.create(engine)
    session = Session(engine, expire_on_commit=False)
    session.add_all([Stock(ticker="NVDA"), Stock(ticker="AMD"), WatchlistItem(ticker="NVDA")])
    session.commit()

    w = SimpleNamespace(
        db=session,
        profile={
            "company_name": "NVIDIA Corporation",
            "officers": [
                {"name": "Mr. Jen-Hsun Huang", "title": "CEO"},
                {"name": "Ms. Colette Kress", "title": "CFO"},
            ],
        },
        episodes=[], searches=[], processed=[], lookups=[], sleeps=[], error=None,
    )

    async def officers(ticker):
        w.lookups.append(ticker)
        return w.profile

    async def search(term):
        w.searches.append(term)
        if w.error:
            raise w.error
        return w.episodes

    async def process(source_id, is_youtube):
        assert not is_youtube
        w.processed.append(source_id)

    async def sleep(seconds):
        w.sleeps.append(seconds)

    monkeypatch.setattr(executives, "fetch_company_officers", officers)
    monkeypatch.setattr(task.podcast_service, "search_episodes", search)
    monkeypatch.setattr(task, "_process_bounded", process)
    monkeypatch.setattr(task, "AsyncSessionLocal", lambda: _AsyncSession(session))
    monkeypatch.setattr(task.asyncio, "sleep", sleep)
    yield w
    session.close()


def _episode(n=1, **overrides):
    return {
        "url": f"https://pod/{n}.mp3", "title": f"Jensen Huang: part {n}", "show": "Big Interviews",
        "feed_url": "https://pod/rss", "description": "The NVIDIA CEO.", "duration_seconds": 3600,
        "published_at": NOW - timedelta(days=2), **overrides,
    }


def _sources(w):
    return w.db.execute(sa.select(Source)).scalars().all()


def test_scan_ingests_and_tags_a_new_appearance_once(world):
    world.episodes = [_episode()]
    result = asyncio.run(task._scan(NOW))

    assert result == {"searched": 2, "new_episodes": 1, "failed_searches": 0}
    assert world.lookups == ["NVDA"]  # AMD isn't on the watchlist
    assert sorted(world.searches) == ["nvidia Huang", "nvidia Kress"]
    assert task.SEARCH_DELAY_SECONDS in world.sleeps
    [source] = _sources(world)
    assert (source.type, source.channel, source.status) == ("podcast", "Big Interviews", "pending")
    assert source.source_metadata["tags"] == ["executive appearance"]
    assert source.source_metadata["executive_appearance"] == {
        "ticker": "NVDA", "name": "Jen-Hsun Huang", "role": "CEO",
    }
    assert "ticker" not in source.source_metadata  # would mark his remarks as self-mentions
    assert world.processed == [str(source.id)]

    # Next day: same episode under another tracking URL, and the officer list is fresh.
    world.episodes = [_episode(url="https://tracker/pod/1.mp3")]
    assert asyncio.run(task._scan(NOW + timedelta(days=1)))["new_episodes"] == 0
    assert len(_sources(world)) == 1 and world.lookups == ["NVDA"]


def test_scan_skips_old_short_and_overlong_episodes(world):
    world.episodes = [
        _episode(1, published_at=NOW - timedelta(days=30)),
        _episode(2, duration_seconds=120),
        _episode(3, duration_seconds=3 * 3600),
        _episode(4, duration_seconds=None),
    ]
    asyncio.run(task._scan(NOW))
    assert [s.url for s in _sources(world)] == ["https://pod/4.mp3"]


def test_scan_caps_new_episodes_and_resumes_next_time(world):
    world.episodes = [_episode(n) for n in range(5)]
    assert asyncio.run(task._scan(NOW))["new_episodes"] == task.MAX_NEW_EPISODES_PER_SCAN == 3
    assert asyncio.run(task._scan(NOW + timedelta(days=1)))["new_episodes"] == 2


def test_subscribed_shows_are_left_to_the_poller_then_tagged(world):
    world.db.add(PodcastFeed(url="https://pod/rss", label="Big Interviews"))
    world.db.commit()
    world.episodes = [_episode()]
    assert asyncio.run(task._scan(NOW))["new_episodes"] == 0
    assert _sources(world) == []

    episode = _episode()
    source = Source(
        type="podcast", url=episode["url"], title=episode["title"], published_at=episode["published_at"],
        status="processing", source_metadata={"summary": "S"},
    )
    world.db.add(source)
    world.db.commit()
    asyncio.run(task._scan(NOW))
    assert source.source_metadata == {"summary": "S"}  # still being written

    source.status = "completed"
    world.db.commit()
    asyncio.run(task._scan(NOW))
    asyncio.run(task._scan(NOW))
    assert source.source_metadata["summary"] == "S"
    assert source.source_metadata["tags"] == ["executive appearance"]
    assert world.processed == []


def test_rate_limit_ends_the_scan_but_other_errors_do_not(world):
    request = httpx.Request("GET", "https://itunes.apple.com/search")
    world.error = httpx.HTTPStatusError("no", request=request, response=httpx.Response(403, request=request))
    assert asyncio.run(task._scan(NOW))["failed_searches"] == 1
    world.error = httpx.ConnectTimeout("slow")
    assert asyncio.run(task._scan(NOW)) == {"searched": 0, "new_episodes": 0, "failed_searches": 2}


def test_executive_list_follows_departures_and_survives_failed_lookups(world):
    def names():
        return {e.name for e in world.db.execute(sa.select(CompanyExecutive)).scalars()}

    asyncio.run(task._scan(NOW))
    assert names() == {"Jen-Hsun Huang", "Colette Kress"}

    # A captured speaker teaches it the name he goes by; the CFO has left.
    stock = world.db.execute(sa.select(Stock).where(Stock.ticker == "NVDA")).scalar_one()
    world.db.add(
        StockMention(
            stock_id=stock.id, speaker_name="Jensen Huang", speaker_role="CEO",
            is_executive_remark=True, mentioned_at=NOW,
        )
    )
    world.db.commit()
    world.profile = {**world.profile, "officers": world.profile["officers"][:1]}
    later = NOW + timedelta(days=8)
    asyncio.run(task._scan(later))
    assert names() == {"Jensen Huang"}

    world.profile = None
    asyncio.run(task._scan(later + timedelta(days=8)))
    assert names() == {"Jensen Huang"}


def test_overlapping_scans_are_skipped(world):
    async def go():
        async with task._scan_lock:
            return await task.scan_executive_appearances()

    assert asyncio.run(go())["searched"] == 0
    assert world.searches == []


# --- migration ------------------------------------------------------------------------


def test_migration_matches_the_model_and_is_rerunnable():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).parents[1] / "alembic" / "versions" / "019_add_company_executives.py"
    spec = importlib.util.spec_from_file_location("migration_019", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with sa.create_engine("sqlite://").connect() as conn:
        conn.execute(sa.text("create table stocks (id char(32) primary key)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()
            columns = {c["name"] for c in sa.inspect(conn).get_columns("company_executives")}
            assert columns == {c.name for c in CompanyExecutive.__table__.columns}
            migration.downgrade()
            assert "company_executives" not in sa.inspect(conn).get_table_names()
