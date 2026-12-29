"""Channels dropped from every metric while their data is kept (The Motley Fool)."""
import asyncio

import pytest

from app.services.calls import get_stock_call_summary, get_stock_calls
from app.services.momentum import (
    get_watchlist_baskets,
    is_excluded_source,
    listed_source_filter,
    load_source_mix,
    scored_source_filter,
)

FOOL = "'the motley fool'"


def _sql(clause) -> str:
    return str(clause.compile(compile_kwargs={"literal_binds": True})).lower()


@pytest.mark.parametrize(
    "source_type, channel, excluded",
    [
        ("youtube", "The Motley Fool", True),
        ("youtube", " the motley fool ", True),
        ("news", "The Motley Fool", True),
        ("reddit", "r/stocks", True),
        ("youtube", "Odd Lots", False),
        ("youtube", None, False),
        (None, None, False),
    ],
)
def test_is_excluded_source(source_type, channel, excluded):
    assert is_excluded_source(source_type, channel) is excluded


def test_scored_filter_drops_the_channel_but_keeps_unnamed_sources():
    sql = _sql(scored_source_filter())
    assert FOOL in sql and "'reddit'" in sql
    assert "coalesce(sources.channel" in sql


def test_sources_page_still_lists_the_channel():
    sql = _sql(listed_source_filter())
    assert FOOL not in sql and "'reddit'" in sql


class _RecordingDB:
    def __init__(self):
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        return self

    def all(self):
        return []

    def scalars(self):
        return self


@pytest.mark.parametrize(
    "query",
    [
        lambda db: get_stock_calls(db, "s1"),
        lambda db: get_stock_call_summary(db, "s1"),
        lambda db: load_source_mix(db, ["s1"]),
        lambda db: get_watchlist_baskets(db, ["s1"]),
    ],
)
def test_every_stock_view_applies_the_filter(query):
    db = _RecordingDB()
    asyncio.run(query(db))
    assert db.statements
    for stmt in db.statements:
        params = [str(v) for v in stmt.compile().params.values()]
        assert any("the motley fool" in p for p in params), str(stmt)
