import asyncio

import pytest

from app.services.momentum import (
    MEDIA_CHANNEL_SOURCE_TYPES,
    MentionStats,
    _DecayUniverse,
    _Universe,
    decay_factor,
    sentiment_shift,
    REDDIT_SENTIMENT_WEIGHT,
    WATCHLIST_BASKETS,
    empty_basket_breakdown,
    is_excluded_source_type,
    load_source_mix,
    scored_source_filter,
    _compute_score,
    confidence_label,
    growth_component,
    sentiment_to_label,
    share_of_voice_percentile,
    shrunk_sentiment,
    source_type_weight,
)


@pytest.mark.parametrize(
    "sentiment, label",
    [
        (100, "positive"),
        (50, "positive"),
        (49.9, "building"),
        (20, "building"),
        (19.9, "mixed"),
        (0, "mixed"),
        (-19.9, "mixed"),
        (-20, "fading"),
        (-49.9, "fading"),
        (-50, "negative"),
        (-100, "negative"),
    ],
)
def test_sentiment_to_label_boundaries(sentiment, label):
    assert sentiment_to_label(sentiment) == label


@pytest.mark.parametrize(
    "total, unique, expected",
    [
        (0, 0, "low"),
        (2, 2, "low"),
        (3, 1, "low"),
        (3, 2, "medium"),
        (9, 5, "medium"),
        (10, 2, "medium"),
        (10, 3, "high"),
        (100, 40, "high"),
    ],
)
def test_confidence_label(total, unique, expected):
    assert confidence_label(total, unique) == expected


# --- growth ---------------------------------------------------------------


def test_growth_flat_activity_is_neutral():
    # 23 mentions over the prior 23 days -> 7 expected this week. Exactly 7 is flat.
    assert growth_component(7, 23) == pytest.approx(0.5)


def test_growth_no_history_no_mentions_is_neutral():
    assert growth_component(0, 0) == pytest.approx(0.5)


def test_growth_single_mention_from_nothing_does_not_saturate():
    # The old formula gave 1.0 here. One Reddit post is not a maxed-out spike.
    g = growth_component(1, 0)
    assert 0.5 < g < 0.85


def test_growth_saturates_on_real_acceleration():
    # 20 mentions in the prior window (~6/week expected) -> 80 this week.
    assert growth_component(80, 20) == 1.0


def test_growth_floors_on_collapse():
    assert growth_component(0, 230) == 0.0


def test_growth_is_monotonic_in_recent_mentions():
    values = [growth_component(r, 23) for r in range(0, 40, 3)]
    assert values == sorted(values)


def test_growth_shrinkage_scales_with_sample_size():
    # Same 2x ratio, but the large sample should be trusted more than the small one.
    small = growth_component(2, 23 / 7)  # expected 1/week, got 2
    large = growth_component(40, 23 * 20 / 7)  # expected 20/week, got 40
    assert large > small


# --- sentiment ------------------------------------------------------------


def test_shrunk_sentiment_zero_mentions_is_zero():
    assert shrunk_sentiment(90, 0) == 0.0


def test_shrunk_sentiment_pulls_small_samples_toward_zero():
    one = shrunk_sentiment(90, 1)
    many = shrunk_sentiment(90, 100)
    assert one < many / 2
    assert many == pytest.approx(90, abs=3)


def test_shrunk_sentiment_is_relative_to_market():
    # +40 when everything averages +40 is not a signal.
    assert shrunk_sentiment(40, 100, market_avg_sentiment=40) == 0.0
    assert shrunk_sentiment(40, 100, market_avg_sentiment=0) > 0
    assert shrunk_sentiment(40, 100, market_avg_sentiment=80) < 0


# --- share of voice -------------------------------------------------------


def test_share_percentile_ranks_within_universe():
    shares = [0.1, 0.2, 0.3, 0.4]
    assert share_of_voice_percentile(0.4, shares) == pytest.approx(0.875)
    assert share_of_voice_percentile(0.1, shares) == pytest.approx(0.125)


def test_share_percentile_midrank_on_ties():
    assert share_of_voice_percentile(0.25, [0.25, 0.25, 0.25, 0.25]) == pytest.approx(0.5)


def test_share_percentile_empty_universe():
    assert share_of_voice_percentile(0.5, []) == 0.0


def test_share_percentile_is_scale_invariant():
    # Ingesting twice as many sources shouldn't change anyone's relative position.
    shares = [0.1, 0.3, 0.6]
    doubled = [s * 2 for s in shares]
    assert share_of_voice_percentile(0.3, shares) == share_of_voice_percentile(0.6, doubled)


# --- composite score ------------------------------------------------------


def _score(**overrides):
    base = dict(
        freq_percentile=0.0, recent_7d=0, prior_23d=0, avg_sentiment=0.0,
        total_mentions=0, unique_sources=0, market_avg_sentiment=0.0,
    )
    base.update(overrides)
    return _compute_score(**base)


def test_score_is_bounded_and_maxes_out():
    assert _score(freq_percentile=1.0, recent_7d=50, prior_23d=0, avg_sentiment=100,
                  total_mentions=1000, unique_sources=5) == pytest.approx(100.0, abs=0.5)


def test_score_for_no_activity_is_neutral_baseline():
    # growth 0.5 (undefined -> neutral) and sentiment 0 -> 0.5; frequency/diversity 0.
    assert _score() == pytest.approx(0.30 * 0.5 * 100 + 0.25 * 0.5 * 100)


def test_score_never_exceeds_bounds_on_extreme_inputs():
    assert 0 <= _score(freq_percentile=5.0, recent_7d=10**6, avg_sentiment=100, total_mentions=10**6, unique_sources=10**6) <= 100
    assert 0 <= _score(freq_percentile=-1.0, prior_23d=10**6, avg_sentiment=-100, total_mentions=10**6) <= 100


def test_diversity_saturates_at_five_sources():
    assert _score(unique_sources=5) == _score(unique_sources=50)


def test_sentiment_moves_score_by_at_most_25_points():
    bearish = _score(avg_sentiment=-100, total_mentions=10**6)
    bullish = _score(avg_sentiment=100, total_mentions=10**6)
    assert bullish - bearish == pytest.approx(25.0, abs=0.1)


def test_one_bullish_mention_barely_moves_score():
    # Confidence is earned: a single +90 mention should be worth only a few points.
    assert _score(avg_sentiment=90, total_mentions=1) - _score() < 6


# --- MentionStats ---------------------------------------------------------


def test_growth_rate_uses_non_overlapping_baseline():
    # 23 in the prior window (7/week expected), 14 this week -> +100%.
    s = MentionStats(recent_7d=14, prior_23d=23)
    assert s.growth_rate == pytest.approx(1.0)


def test_growth_rate_with_no_history():
    assert MentionStats(recent_7d=3, prior_23d=0).growth_rate == 1.0
    assert MentionStats(recent_7d=0, prior_23d=0).growth_rate == 0.0


def test_weighted_avg_sentiment_handles_zero_weight():
    assert MentionStats().w_avg_sentiment == 0.0
    assert MentionStats(w_total=2.0, w_sentiment_sum=100.0).w_avg_sentiment == 50.0


# --- per-channel weighting --------------------------------------------------


@pytest.mark.parametrize(
    "source_type, expected",
    [
        ("reddit", REDDIT_SENTIMENT_WEIGHT),
        ("wallstreetbets", REDDIT_SENTIMENT_WEIGHT),
        ("r/wallstreetbets", REDDIT_SENTIMENT_WEIGHT),
        ("r/stocks", REDDIT_SENTIMENT_WEIGHT),
        ("Reddit", REDDIT_SENTIMENT_WEIGHT),  # matched case-insensitively
        ("news", 1.0),
        ("youtube", 1.0),
        ("podcast", 1.0),
        ("earnings_call", 1.0),
        ("10-K", 1.0),
        ("something-new", 1.0),  # unknown channels are full weight
        (None, 1.0),
        ("", 1.0),
    ],
)
def test_source_type_weight(source_type, expected):
    assert source_type_weight(source_type) == expected


def test_reddit_counts_for_less_than_other_channels():
    assert 0 < source_type_weight("reddit") < source_type_weight("news")


def test_reddit_sentiment_moves_score_less_than_news_sentiment():
    """Same bullish reading, same mention count: the Reddit-sourced version must
    score lower because its weighted mention total is smaller."""
    def score(weight):
        return _compute_score(
            freq_percentile=0.5,
            recent_7d=5 * weight,
            prior_23d=5 * weight,
            avg_sentiment=80.0,
            total_mentions=5 * weight,
            unique_sources=3,
        )

    assert score(REDDIT_SENTIMENT_WEIGHT) < score(1.0)


# --- excluded channels (Reddit removed from the product) ------------------------


@pytest.mark.parametrize(
    "source_type, excluded",
    [
        ("reddit", True),
        ("Reddit", True),
        ("wallstreetbets", True),
        ("r/wallstreetbets", True),
        ("r/stocks", True),
        ("news", False),
        ("x", False),
        ("10-K", False),
        ("", False),
        (None, False),
    ],
)
def test_is_excluded_source_type(source_type, excluded):
    assert is_excluded_source_type(source_type) is excluded


def test_reddit_is_not_a_watchlist_basket_or_trending_channel():
    assert "reddit" not in WATCHLIST_BASKETS
    assert "reddit" not in MEDIA_CHANNEL_SOURCE_TYPES
    assert "reddit" not in empty_basket_breakdown()


def test_scored_source_filter_excludes_every_reddit_type():
    sql = str(scored_source_filter().compile(compile_kwargs={"literal_binds": True})).lower()
    assert "not in" in sql
    for t in ("reddit", "wallstreetbets", "r/wallstreetbets", "r/stocks"):
        assert f"'{t}'" in sql
    # Untyped sources must survive the filter rather than NULL out of it.
    assert "coalesce" in sql


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, _q):
        return _Rows(self._rows)


def test_source_mix_drops_reddit_mentions():
    rows = [
        ("s1", "reddit", 7),
        ("s1", "news", 3),
        ("s1", "10-K", 2),
        ("s2", "r/stocks", 4),
    ]
    mix = asyncio.run(load_source_mix(_FakeDB(rows), ["s1", "s2"]))
    assert mix == {"s1": {"filings": 2, "media": 3}}


# --- 30-day windowing of sentiment and diversity ------------------------------


def test_score_ignores_sentiment_and_sources_older_than_30_days():
    """Two stocks with identical last-30-day activity score the same, no matter how
    glowing or broad-based one of them was before that."""
    recent = dict(w_recent_7d=2.0, w_recent_30d=4.0, w_prior_23d=2.0,
                  w_sentiment_sum_30d=-160.0, unique_sources_30d=1)
    fresh = MentionStats(w_total=4.0, w_sentiment_sum=-160.0, unique_sources=1, **recent)
    # Same recent window, plus a long bullish history from many sources.
    veteran = MentionStats(w_total=104.0, w_sentiment_sum=-160.0 + 100 * 90.0, unique_sources=12, **recent)
    universe = _Universe([fresh, veteran])
    assert universe.score(fresh) == universe.score(veteran)


def test_market_avg_sentiment_uses_30_day_window():
    a = MentionStats(w_total=100.0, w_sentiment_sum=5000.0, w_recent_30d=2.0, w_sentiment_sum_30d=20.0)
    b = MentionStats(w_total=2.0, w_sentiment_sum=-40.0, w_recent_30d=2.0, w_sentiment_sum_30d=-40.0)
    assert _Universe([a, b]).market_avg_sentiment == pytest.approx(-5.0)


def test_weighted_avg_sentiment_30d_handles_zero_weight():
    assert MentionStats().w_avg_sentiment_30d == 0.0
    assert MentionStats(w_recent_30d=2.0, w_sentiment_sum_30d=60.0).w_avg_sentiment_30d == 30.0


# --- research candidates: recency decay and sentiment shift ---------------------


def test_decay_factor_halves_every_half_life():
    assert decay_factor(0) == 1.0
    assert decay_factor(7) == pytest.approx(0.5)
    assert decay_factor(14) == pytest.approx(0.25)
    assert decay_factor(-1) == 1.0  # clock skew never boosts a mention


def test_sentiment_shift_is_none_without_both_windows():
    assert sentiment_shift(50.0, 1.0, 0.0, 0.0) is None
    assert sentiment_shift(0.0, 0.0, 50.0, 1.0) is None


def test_sentiment_shift_sign_and_shrinkage():
    # +60 this week vs. 0 before: positive, shrunk well below 60 on thin data,
    # and closer to 60 as both windows fill up.
    thin = sentiment_shift(60.0, 1.0, 0.0, 1.0)
    thick = sentiment_shift(60.0 * 50, 50.0, 0.0, 50.0)
    assert 0 < thin < thick < 60
    assert sentiment_shift(0.0, 5.0, 300.0, 5.0) < 0


def test_mention_stats_sentiment_shift_splits_30d_into_7d_and_prior():
    s = MentionStats(w_recent_7d=10.0, w_prior_23d=10.0, w_sentiment_sum_7d=-200.0, w_sentiment_sum_30d=300.0)
    # 7d avg -20, prior avg (300 - -200)/10 = +50 -> shift is -70 before shrinkage.
    assert s.sentiment_shift == pytest.approx(sentiment_shift(-200.0, 10.0, 500.0, 10.0))
    assert s.sentiment_shift < 0


def test_decay_universe_scores_decayed_view_not_30d_window():
    # Identical 30-day windows, but b's attention is more recent -> higher decayed
    # share, so the decay score separates them while the windowed score can't.
    common = dict(w_recent_7d=1.0, w_prior_23d=1.0, w_recent_30d=2.0, w_sentiment_sum_30d=0.0, unique_sources_30d=2)
    a = MentionStats(d_weight=0.5, d_sentiment_sum=0.0, d_sources=0.5, **common)
    b = MentionStats(d_weight=1.5, d_sentiment_sum=0.0, d_sources=1.5, **common)
    assert _Universe([a, b]).score(a) == _Universe([a, b]).score(b)
    du = _DecayUniverse([a, b])
    assert du.score(b) > du.score(a)
