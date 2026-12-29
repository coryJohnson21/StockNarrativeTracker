"""Each show counts once per stock per day, run against a real (SQLite) table."""
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select, text

from app.models.models import Source, StockMention, ThemeMention
from app.services.momentum import counted_mention_filter

NVDA, TSLA = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def count():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def add_timezone(conn, _):
        # Postgres's timezone(): US Eastern as a fixed UTC-5 is enough for December.
        def shift(zone, value):
            if zone == "UTC" or value is None:
                return value
            return (datetime.fromisoformat(value) - timedelta(hours=5)).isoformat(" ")

        conn.create_function("timezone", 2, shift)

    def run(mentions, model=StockMention):
        """mentions: (type, channel, parent, 'YYYY-MM-DD HH:MM'). Returns the times counted."""
        parent = "stock_id" if model is StockMention else "theme_id"
        with engine.connect() as c:
            c.execute(text("create table sources (id text, type text, channel text)"))
            c.execute(text(f"create table {model.__tablename__} (id text, source_id text, {parent} text, mentioned_at text)"))
            for kind, channel, pid, at in mentions:
                sid = uuid.uuid4().hex
                c.execute(text("insert into sources values (:i, :t, :c)"), {"i": sid, "t": kind, "c": channel})
                c.execute(text(f"insert into {model.__tablename__} values (:i, :s, :p, :a)"),
                          {"i": uuid.uuid4().hex, "s": sid, "p": pid.hex, "a": f"{at}:00.000000"})
            q = select(model.mentioned_at).join(Source, model.source_id == Source.id).where(counted_mention_filter(model))
            return sorted(f"{at:%d %H:%M}" for (at,) in c.execute(q))

    return run


def test_a_show_counts_once_per_stock_per_day(count):
    show = ("podcast", "Bloomberg Stock Movers")
    assert count([
        (*show, NVDA, "2026-12-28 17:00"), (*show, NVDA, "2026-12-28 14:00"), (*show, NVDA, "2026-12-28 21:00"),
        (*show, TSLA, "2026-12-28 15:00"), (*show, NVDA, "2026-12-29 14:00"),
    ]) == ["28 14:00", "28 15:00", "29 14:00"]


def test_other_shows_the_same_day_still_count(count):
    assert len(count([
        ("podcast", "Bloomberg Stock Movers", NVDA, "2026-12-28 14:00"),
        ("youtube", "Squawk Pod", NVDA, "2026-12-28 14:30"),
        ("youtube", " squawk pod", NVDA, "2026-12-28 15:30"),   # same show, sloppier label
    ])) == 2


def test_the_day_is_the_us_day(count):
    show = ("podcast", "Bloomberg Stock Movers")
    # 01:00 UTC on the 29th is the evening of the 28th in New York.
    assert count([(*show, NVDA, "2026-12-28 20:00"), (*show, NVDA, "2026-12-29 01:00"),
                  (*show, NVDA, "2026-12-29 14:00")]) == ["28 20:00", "29 14:00"]


def test_filings_posts_and_unnamed_sources_are_left_alone(count):
    at = "2026-12-28 14:00"
    rows = [(kind, name, NVDA, at) for kind, name in
            (("8-K", "NVIDIA"), ("x", "someone"), ("podcast", ""), ("youtube", None)) for _ in range(2)]
    assert len(count(rows)) == 8


def test_themes_follow_the_same_rule(count):
    show = ("podcast", "Bloomberg Stock Movers")
    assert len(count([(*show, NVDA, "2026-12-28 14:00"), (*show, NVDA, "2026-12-28 17:00")], ThemeMention)) == 1
