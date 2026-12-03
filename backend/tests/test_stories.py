import json
import math
from datetime import date, datetime, timedelta

import pytest

from app.services.research import PriceSeries
from app.services.stories import (
    best_match,
    channel_key,
    clean_headline,
    fallback_headline,
    parse_story_verdict,
    price_reaction,
    spread_metrics,
    update_centroid,
)


def _unit(*coords):
    n = math.sqrt(sum(c * c for c in coords))
    return [c / n for c in coords]


# --- matching -------------------------------------------------------------------


def test_best_match_picks_most_similar_above_threshold():
    centroids = [_unit(1, 0), _unit(1, 1), _unit(0, 1)]
    assert best_match(_unit(1, 0.9), centroids, threshold=0.75) == 1
    assert best_match(_unit(1, 0), centroids, threshold=0.75) == 0


def test_best_match_returns_none_below_threshold():
    assert best_match(_unit(1, 0), [_unit(0, 1)], threshold=0.75) is None
    assert best_match(_unit(1, 0), [], threshold=0.75) is None


def test_update_centroid_is_running_mean():
    c = update_centroid([1.0, 0.0], 1, [0.0, 1.0])
    assert c == pytest.approx([0.5, 0.5])
    c = update_centroid(c, 2, [0.0, 1.0])
    assert c == pytest.approx([1 / 3, 2 / 3])


def test_channel_key_falls_back_to_source_type():
    assert channel_key("r/stocks", "reddit") == "r/stocks"
    assert channel_key("  ", "youtube") == "youtube"
    assert channel_key(None, None) == "unknown"


# --- model output -----------------------------------------------------------------


def test_parse_verdict_match_is_one_based():
    v = parse_story_verdict(json.dumps({"match": 2, "headline": None, "kind": "event"}), 3)
    assert v == {"match": 1, "headline": None, "kind": "event"}


def test_parse_verdict_new_story():
    v = parse_story_verdict(json.dumps({"match": None, "headline": "CEO steps down amid scandal.", "kind": "event"}), 3)
    assert v == {"match": None, "headline": "CEO steps down amid scandal", "kind": "event"}


@pytest.mark.parametrize("match", [0, 4, -1, True, "abc", 1.0e9])
def test_parse_verdict_out_of_range_match_is_no_match(match):
    assert parse_story_verdict(json.dumps({"match": match, "headline": "x", "kind": "event"}), 3)["match"] is None


def test_parse_verdict_accepts_numeric_string():
    assert parse_story_verdict(json.dumps({"match": "1", "kind": "commentary"}), 2)["match"] == 0


def test_parse_verdict_rejects_unknown_kind_and_bad_json():
    assert parse_story_verdict(json.dumps({"match": None, "kind": "rumor"}), 0)["kind"] is None
    assert parse_story_verdict("not json", 2) is None
    assert parse_story_verdict("[1, 2]", 2) is None


def test_clean_headline():
    assert clean_headline('  "Guidance raised   for FY27."  ') == "Guidance raised for FY27"
    assert clean_headline("") is None
    assert clean_headline(None) is None
    long = clean_headline("x" * 300)
    assert len(long) == 140 and long.endswith("…")


def test_fallback_headline_uses_first_sentence():
    assert fallback_headline("Shares fell 5% on the news. Analysts were split.") == "Shares fell 5% on the news"
    assert fallback_headline(None) == "Untitled story"


# --- spread -----------------------------------------------------------------------

T0 = datetime(2026, 11, 10, 9, 0)


def test_spread_crosses_on_third_distinct_outlet():
    members = [
        (T0, "r/stocks"),
        (T0 + timedelta(hours=1), "r/stocks"),  # same outlet again: doesn't count
        (T0 + timedelta(hours=5), "Squawk Pod"),
        (T0 + timedelta(hours=20), "@DeItaone"),
        (T0 + timedelta(hours=30), "The Compound"),
    ]
    s = spread_metrics(members)
    assert s["crossed_at"] == T0 + timedelta(hours=20)
    assert s["hours_to_spread"] == 20.0
    assert s["channel_count"] == 4
    assert s["channels"][0] == "r/stocks"
    assert s["mentions_24h"] == 4
    assert s["last_seen"] == T0 + timedelta(hours=30)


def test_spread_too_slow_never_crosses():
    members = [(T0, "a"), (T0 + timedelta(days=1), "b"), (T0 + timedelta(days=5), "c"), (T0 + timedelta(days=5, hours=1), "d")]
    s = spread_metrics(members, channels_needed=3, window_hours=72)
    assert s["crossed_at"] is None
    assert s["hours_to_spread"] is None
    assert s["channel_count"] == 4


def test_spread_empty():
    assert spread_metrics([]) is None


# --- price reaction -----------------------------------------------------------------


def _series(start: date, closes: list[float]) -> PriceSeries:
    # Consecutive calendar days are fine here: only ordering and gaps matter.
    return PriceSeries([(start + timedelta(days=i), c) for i, c in enumerate(closes)])


def test_price_reaction_from_close_before_story():
    stock = _series(date(2026, 11, 1), [100, 100, 90, 80])  # story breaks 11/3
    spy = _series(date(2026, 11, 1), [500, 500, 495, 490])
    r = price_reaction(stock, spy, date(2026, 11, 3))
    assert r["base_date"] == "2026-11-02"
    assert r["day1_pct"] == pytest.approx(-10.0)
    assert r["since_pct"] == pytest.approx(-20.0)
    assert r["since_excess_pct"] == pytest.approx(-20.0 - (-2.0))
    assert r["as_of"] == "2026-11-04"
    assert r["trading_days"] == 2


def test_price_reaction_no_close_since_story():
    stock = _series(date(2026, 11, 1), [100, 101])
    r = price_reaction(stock, None, date(2026, 11, 5))
    assert r["day1_pct"] is None and r["since_pct"] is None


def test_price_reaction_gap_or_no_history():
    stock = _series(date(2026, 10, 1), [100, 101])
    assert price_reaction(stock, None, date(2026, 11, 20)) is None  # last close weeks before
    assert price_reaction(stock, None, date(2026, 9, 1)) is None  # nothing before the story
    assert price_reaction(None, None, date(2026, 11, 1)) is None


def test_price_reaction_without_benchmark():
    stock = _series(date(2026, 11, 1), [100, 110])
    r = price_reaction(stock, None, date(2026, 11, 2))
    assert r["since_pct"] == pytest.approx(10.0)
    assert r["since_excess_pct"] is None


# --- Reddit is excluded from metrics, stories included ----------------------------


class _RecordingDB:
    def __init__(self):
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)

        class _R:
            def all(self):
                return []

        return _R()

    async def commit(self):
        pass


def test_assign_mentions_skips_excluded_sources():
    import asyncio
    import uuid
    from app.services.stories import assign_mentions

    db = _RecordingDB()
    assert asyncio.run(assign_mentions(db, [uuid.UUID(int=1)], use_model=False)) == set()
    sql = str(db.statements[0].compile(compile_kwargs={"literal_binds": True})).lower()
    assert "not in" in sql and "'reddit'" in sql
