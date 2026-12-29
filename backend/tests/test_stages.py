from datetime import datetime, timedelta

import pytest

from app.services.stages import (
    Coverage, CoverageHistory, StageObservation, classify_stage, classify_tone, pace, summarize_stages,
)

NOW = datetime(2026, 11, 20, 12)
NORMAL = 7 / 23


def cov(recent=0, prior=0, sources=5, sentiment=0.0, is_new=False, novelty=0.6):
    return Coverage(recent, prior, sources, sentiment, is_new, novelty)


def mention(days_ago, sentiment=0.0, source=None, pid="A", novelty=0.6):
    return (pid, NOW - timedelta(days=days_ago), sentiment, source or f"{pid}-{days_ago}", novelty)


@pytest.mark.parametrize("coverage, expected", [
    (cov(recent=8, prior=6), "building"),
    (cov(recent=3, prior=10), "steady"),
    (cov(recent=0, prior=10), "fading"),
    (cov(recent=1, prior=1), "quiet"),                          # too thin to call a trend
    (cov(recent=0, prior=0), "quiet"),
    (cov(recent=2, sources=2, is_new=True), "emerging"),
    (cov(recent=2, sources=1, is_new=True), "quiet"),           # one source isn't a story yet
])
def test_stage(coverage, expected):
    assert classify_stage(coverage, NORMAL) == expected


def test_stage_ignores_sentiment():
    assert classify_stage(cov(8, 6, sentiment=-80), NORMAL) == classify_stage(cov(8, 6, sentiment=80), NORMAL)


def test_a_market_wide_lull_is_not_fading():
    c = cov(recent=2, prior=15)
    assert classify_stage(c, NORMAL) == "fading"
    assert classify_stage(c, volume_ratio=0.13) == "steady"


def test_one_unexpected_mention_is_not_a_surge():
    assert pace(1, 2, NORMAL) < 1.25


@pytest.mark.parametrize("coverage, expected", [
    (cov(3, 0, 2, 20), "positive"), (cov(3, 0, 2, 19), "mixed"), (cov(3, 0, 2, -20), "negative"),
    (cov(2, 0, 2, 90), None), (cov(5, 0, 1, 90), None),
])
def test_tone_needs_three_mentions_from_two_sources(coverage, expected):
    assert classify_tone(coverage) == expected


def test_reading_uses_only_what_was_published_by_then():
    h = CoverageHistory([mention(20), mention(2), mention(1), mention(0)])
    c = h.coverage("A", NOW - timedelta(days=10))
    assert (c.recent, c.prior) == (0, 1)
    assert h.coverage("A", NOW).recent == 3


def test_window_edges_and_first_seen():
    h = CoverageHistory([mention(40), mention(10), mention(3)])
    c = h.coverage("A", NOW)
    assert (c.recent, c.prior, c.is_new) == (1, 1, False)
    assert h.coverage("A", NOW - timedelta(days=39)).is_new


def test_unknown_parent_reads_quiet():
    r = CoverageHistory([mention(1)]).read("missing", NOW)
    assert (r.stage, r.tone) == ("quiet", None)


def test_crowded_is_loud_one_sided_and_repetitive():
    loud = [mention(d, 80, novelty=0.1) for d in (1, 2, 3, 4, 5)] + [mention(50, 80)]
    others = [mention(1, pid=p) for p in "BCDEFG"]
    assert CoverageHistory(loud + others).read("A", NOW).stage == "crowded"
    fresh = [mention(d, 80, novelty=0.9) for d in (1, 2, 3, 4, 5)] + [mention(50, 80)]
    assert CoverageHistory(fresh + others).read("A", NOW).stage == "building"


def test_a_one_day_blip_does_not_change_the_stage():
    # Prior coverage keeps the pace steady; a burst on the last day lifts it to building.
    steady = [mention(d) for d in (60, 28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 6, 4, 2)]
    burst = [mention(0, source=f"burst-{i}") for i in range(6)]
    filler = [mention(d, pid=f"P{d}", source=f"f{d}") for d in range(30)]
    h = CoverageHistory(steady + burst + filler)
    assert h._raw_stage("A", NOW) == "building"
    assert h.stage("A", NOW) == "steady"
    assert h.stage("A", NOW + timedelta(days=1)) == "building"      # held for a second day


def test_confirmation_uses_nothing_published_later():
    early = [mention(d) for d in (12, 11, 10)]
    at = NOW - timedelta(days=9)
    assert CoverageHistory(early).stage("A", at) == CoverageHistory(early + [mention(1), mention(0)]).stage("A", at)


def test_transitions_are_newest_first_and_skip_the_silence_before_coverage():
    h = CoverageHistory([mention(d) for d in (12, 11, 10)])
    t = h.transitions("A", NOW, days=60)
    assert t[-1] == {"date": (NOW - timedelta(days=10)).date().isoformat(), "stage": "emerging"}
    assert [x["date"] for x in t] == sorted((x["date"] for x in t), reverse=True)


def test_backtest_edge_is_against_covered_stocks_on_the_same_day():
    obs = []
    for day in range(60):
        obs.append(StageObservation("A", day, "building", "mixed", day == 0, 0.05 + day / 10000))
        obs.append(StageObservation("B", day, "fading", "mixed", False, 0.01))
        obs.append(StageObservation("C", day, "quiet", None, False, 0.50))   # not in the baseline
    out = {g["name"]: g for g in summarize_stages(obs, horizon=20)["stages"]}
    assert out["building"]["blocks"] == 3                       # 60 overlapping days are 3 samples
    assert out["building"]["edge_pct"] == pytest.approx(2.15, abs=0.01)
    assert out["fading"]["edge_pct"] == pytest.approx(-2.15, abs=0.01)
    assert out["building"]["entries"] == 1
