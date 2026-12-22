import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.database import get_db
from app.routers import stocks as stocks_router
from app.services.mention_search import MAX_TERMS, search_stock_mentions, search_terms, term_pattern

NOW = datetime(2026, 12, 21, 12, 0)


class _DB:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        return SimpleNamespace(all=lambda: self.rows)


def _row():
    return (
        SimpleNamespace(context="Data center demand is strong.", sentiment_score=60.0, mentioned_at=NOW),
        SimpleNamespace(title="Closing Bell", type="youtube", channel="CNBC", url="https://x/1"),
        SimpleNamespace(ticker="NVDA", company_name="NVIDIA"),
    )


def test_terms_keep_phrases_and_drop_punctuation_and_repeats():
    assert search_terms('$NVDA "data  center" demand, demand?') == ["nvda", "data center", "demand"]
    assert search_terms(' "" ?! ') == []
    assert len(search_terms(" ".join(f"w{i}" for i in range(50)))) == MAX_TERMS


def test_short_terms_match_whole_words_and_long_ones_match_prefixes():
    assert term_pattern("ai") == r"\mai\M"
    assert term_pattern("chip") == r"\mchip"


def test_pattern_escapes_regex_characters():
    assert term_pattern("a.*b") == r"\ma\.\*b"
    assert term_pattern("c++") == r"\mc\+\+"


def test_query_requires_every_term_and_excludes_unscored_sources():
    db = _DB()
    asyncio.run(search_stock_mentions(db, "nvda margins", days=7, limit=5, now=NOW))
    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    sql, params = str(compiled), compiled.params.values()
    # Three text columns per term, and the two terms are ANDed.
    assert sql.count("~*") == 6
    assert ") AND (lower(stocks.ticker)" in sql
    assert "NOT IN" in sql
    assert r"\mmargins" in params and "nvda" in params
    assert datetime(2026, 12, 14, 12, 0) in params


def test_blank_query_does_not_reach_the_database():
    db = _DB()
    assert asyncio.run(search_stock_mentions(db, "?!", now=NOW)) == []
    assert db.statements == []


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(stocks_router.router, prefix="/api")

    async def _db():
        yield _DB([_row()])

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


def test_endpoint_returns_sourced_mentions(client):
    body = client.get("/api/stocks/mentions/search", params={"q": "demand"}).json()
    assert (body["query"], body["window_days"]) == ("demand", 30)
    assert body["mentions"] == [
        {
            "ticker": "NVDA",
            "company_name": "NVIDIA",
            "context": "Data center demand is strong.",
            "sentiment_score": 60.0,
            "mentioned_at": "2026-12-21T12:00:00",
            "source_title": "Closing Bell",
            "source_type": "youtube",
            "source_channel": "CNBC",
            "source_url": "https://x/1",
        }
    ]


@pytest.mark.parametrize("query", ["", "q=", "q=a&days=0", "q=a&days=366", "q=a&limit=101"])
def test_endpoint_rejects_bad_input(client, query):
    assert client.get(f"/api/stocks/mentions/search?{query}").status_code == 422
