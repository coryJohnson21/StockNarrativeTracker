import asyncio
import importlib.util
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.models.models import StockMention, ThemeMention
from app.services import extraction
from app.services.momentum import (
    EXECUTIVE_REMARK_WEIGHT, SELF_MENTION_WEIGHT, _mention_weight_expr, speaker_weight,
)
from app.services.signals import executive_remark_signal
from app.services.speakers import (
    clean_speaker, is_executive_remark, is_executive_role, same_company, speaker_payload,
)

JENSEN = {"name": "Jensen Huang", "role": "CEO", "company": "NVIDIA"}


# --- cleaning ------------------------------------------------------------------


def test_clean_speaker_normalizes_blanks_and_whitespace():
    raw = {"name": " Jensen \n Huang ", "role": "CEO", "company": "N/A", "extra": 1}
    assert clean_speaker(raw) == {"name": "Jensen Huang", "role": "CEO", "company": None}


@pytest.mark.parametrize(
    "raw",
    [None, "Jensen Huang", [], {}, {"name": "Unknown", "role": None}, {"company": "CNBC"}, {"name": 7}],
)
def test_clean_speaker_rejects_unidentified(raw):
    assert clean_speaker(raw) is None


def test_clean_speaker_keeps_a_role_without_a_name():
    assert clean_speaker({"role": "Analyst", "company": "Goldman Sachs"})["role"] == "Analyst"


# --- who counts as an executive --------------------------------------------------


@pytest.mark.parametrize(
    "role, expected",
    [
        ("CEO", True),
        ("Founder and CEO", True),
        ("Chief Financial Officer", True),
        ("COO", True),
        ("President", True),
        ("Executive Vice President and CFO", True),
        ("Co-founder", True),
        ("Executive Chairman", True),
        ("Interim CEO", True),
        ("Vice President", False),
        ("Senior Vice-President", False),
        ("Former CEO", False),
        ("ex-CEO", False),
        ("Analyst", False),
        ("Anchor", False),
        ("Chief Market Strategist", False),
        ("Portfolio Manager", False),
        ("", False),
        (None, False),
    ],
)
def test_is_executive_role(role, expected):
    assert is_executive_role(role) is expected


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ("NVIDIA", "NVIDIA Corporation", True),
        ("Meta", "Meta Platforms, Inc.", True),
        ("Amazon", "Amazon.com, Inc.", True),
        ("The Coca-Cola Company", "Coca-Cola", True),
        ("Apple", "Apple Hospitality REIT", False),
        ("American Airlines", "American Express", False),
        (None, None, False),
        ("The Company", "Holdings Inc", False),  # nothing left once suffixes go
    ],
)
def test_same_company(a, b, expected):
    assert same_company(a, b) is expected


def test_executive_on_their_own_company_is_first_hand():
    assert is_executive_remark(JENSEN, "NVDA", "NVIDIA Corporation", None)
    assert is_executive_remark({**JENSEN, "company": "nvda"}, "NVDA")


@pytest.mark.parametrize(
    "speaker, ticker, company",
    [
        (JENSEN, "TSM", "Taiwan Semiconductor"),                      # someone else's company
        ({**JENSEN, "role": "Anchor"}, "NVDA", "NVIDIA"),
        ({**JENSEN, "company": None}, "NVDA", "NVIDIA"),              # employer unknown
        ({**JENSEN, "name": None}, "NVDA", "NVIDIA"),                 # "the CEO said" is a report
        ({}, "NVDA", "NVIDIA"),
        (None, "NVDA", "NVIDIA"),
    ],
)
def test_not_first_hand(speaker, ticker, company):
    assert not is_executive_remark(speaker, ticker, company)


# --- extraction ------------------------------------------------------------------


def _fake_completion(payload, seen):
    async def create(_client, **kwargs):
        seen.append(kwargs["messages"][0]["content"])
        message = SimpleNamespace(content=json.dumps(payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    return create


def test_extraction_returns_speaker_and_prompts_with_the_episode_title(monkeypatch):
    seen = []
    payload = {"stocks": [{"ticker": "NVDA", "speaker": JENSEN}, {"ticker": "AMD"}]}
    monkeypatch.setattr(extraction, "_create_with_retry", _fake_completion(payload, seen))
    monkeypatch.setattr(extraction.openai, "AsyncOpenAI", lambda **_: None)

    result = asyncio.run(
        extraction.extract_from_transcript("text", "Some Podcast", episode_title="Jensen Huang on AI demand")
    )

    assert [s["speaker"] for s in result["stocks"]] == [JENSEN, None]
    assert "Jensen Huang on AI demand" in seen[0]
    assert '"speaker": {"name"' in seen[0]  # braces survived str.format


# --- scoring -----------------------------------------------------------------------


def test_speaker_weight():
    assert speaker_weight(False, False) == 1.0
    assert speaker_weight(False, True) == EXECUTIVE_REMARK_WEIGHT > 1.0
    # A CEO quote in the company's own press release stays discounted.
    assert speaker_weight(True, True) == speaker_weight(True, False) == SELF_MENTION_WEIGHT


@pytest.mark.parametrize("is_self", [True, False])
@pytest.mark.parametrize("is_executive", [True, False])
def test_sql_weight_matches_python_weight(is_self, is_executive):
    """Evaluates the real SQL expression, so the live score and the snapshot rebuild
    can't drift apart."""
    from app.models.models import Source

    engine = sa.create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(sa.text("create table sources (type text, reliability_weight float)"))
        conn.execute(sa.text("create table stock_mentions (is_self_mention bool, is_executive_remark bool)"))
        conn.execute(sa.text("insert into sources values ('news', 1.0)"))
        conn.execute(sa.text("insert into stock_mentions values (:s, :e)"), {"s": is_self, "e": is_executive})
        weight = conn.execute(
            sa.select(_mention_weight_expr(StockMention)).select_from(sa.join(StockMention, Source, sa.true()))
        ).scalar_one()
    assert weight == pytest.approx(speaker_weight(is_self, is_executive))


def test_theme_mentions_have_no_speaker_weight():
    assert "is_executive_remark" not in str(_mention_weight_expr(ThemeMention))


# --- signal -------------------------------------------------------------------------


def _remark(**overrides):
    base = dict(
        speaker_name="Jensen Huang", speaker_role="CEO", speaker_company="NVIDIA",
        context="Says demand for Blackwell is far ahead of supply.", sentiment_score=70.0,
        mentioned_at=datetime(2026, 12, 18), channel="No Priors", type="podcast",
    )
    return SimpleNamespace(**{**base, **overrides})


def test_executive_remark_signal_quotes_the_newest():
    s = executive_remark_signal("NVDA", [_remark(), _remark(context="older")])
    assert s["title"] == "CEO of NVIDIA spoke on NVDA"
    assert s["severity"] == "watch"
    assert s["detail"].startswith("Jensen Huang on No Priors, Dec 18: Says demand")
    assert "2 first-hand" in s["detail"] and "older" not in s["detail"]


def test_executive_remark_signal_without_context_or_channel():
    s = executive_remark_signal("NVDA", [_remark(context=None, channel=None, sentiment_score=None)])
    assert s["detail"] == "Jensen Huang on podcast, Dec 18."


def test_no_executive_remarks_is_silent():
    assert executive_remark_signal("NVDA", []) is None


# --- API payload ----------------------------------------------------------------------


def test_speaker_payload():
    mention = StockMention(
        speaker_name="Jensen Huang", speaker_role="CEO", speaker_company="NVIDIA", is_executive_remark=True
    )
    assert speaker_payload(mention) == {**JENSEN, "first_hand": True}
    assert speaker_payload(StockMention()) is None


# --- migration ------------------------------------------------------------------------


def test_migration_adds_and_removes_columns_and_is_rerunnable():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).parents[1] / "alembic" / "versions" / "018_add_mention_speaker.py"
    spec = importlib.util.spec_from_file_location("migration_018", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def columns(conn):
        return {c["name"] for c in sa.inspect(conn).get_columns("stock_mentions")}

    added = {"speaker_name", "speaker_role", "speaker_company", "is_executive_remark"}
    with sa.create_engine("sqlite://").connect() as conn:
        conn.execute(sa.text("create table stock_mentions (id integer)"))
        conn.execute(sa.text("insert into stock_mentions values (1)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()
            assert columns(conn) == {"id"} | added
            assert not conn.execute(sa.text("select is_executive_remark from stock_mentions")).scalar_one()
            migration.downgrade()
            assert columns(conn) == {"id"}
