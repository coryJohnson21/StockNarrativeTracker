from datetime import datetime

import pytest

from app.services.alerts import label_alert, spread_phrase, story_alert_severity, story_alert_text, story_tone


def test_story_tone():
    assert story_tone(45) == "Bullish"
    assert story_tone(-20) == "Bearish"
    assert story_tone(5) is None


def test_story_alert_severity():
    assert story_alert_severity(3, 10) == "watch"
    assert story_alert_severity(3, -45) == "alert"   # strongly one-sided
    assert story_alert_severity(5, 0) == "alert"     # travelling widely


@pytest.mark.parametrize(
    "first_seen, hours, expected",
    [
        (datetime(2026, 11, 12), 0.0, "the same day"),          # day-granular source
        (datetime(2026, 11, 12), 20.0, "the same day"),
        (datetime(2026, 11, 12), 30.0, "by the next day"),
        (datetime(2026, 11, 12), 50.0, "within 2 days"),
        (datetime(2026, 11, 12, 9, 30), 0.5, "within the hour"),
        (datetime(2026, 11, 12, 9, 30), 6.2, "within 6h"),
        (datetime(2026, 11, 12, 9, 30), 49.0, "within 2 days"),
        (datetime(2026, 11, 12, 9, 30), None, None),
    ],
)
def test_spread_phrase(first_seen, hours, expected):
    assert spread_phrase(first_seen, hours) == expected


def test_story_alert_text():
    title, detail = story_alert_text("CEO steps down amid scandal", -48, "r/stocks", datetime(2026, 11, 10, 14, 0), 5, 6.0)
    assert title == "Bearish story spreading: CEO steps down amid scandal"
    assert detail == "First reported by r/stocks on Nov 10. Reached 3 outlets within 6h; 5 so far."

    title, detail = story_alert_text("Buyback expanded", 5, "8-K", datetime(2026, 11, 10), 3, 0.0)
    assert title == "Story spreading: Buyback expanded"
    assert detail == "First reported by 8-K on Nov 10. Reached 3 outlets the same day."


def test_label_alert_direction_and_severity():
    a = label_alert("building", "mixed", 15)
    assert a["severity"] == "watch"
    assert a["title"] == "Tone weakened: Positive → Mixed"
    assert a["detail"] == "Mention-weighted sentiment is now +15."

    assert label_alert("building", "fading", -25)["severity"] == "alert"   # skips mixed
    assert label_alert("mixed", "fading", -25)["severity"] == "alert"      # into negative
    assert label_alert("mixed", "building", 22)["title"] == "Tone improved: Mixed → Positive"


def test_label_alert_ignores_moves_within_one_tone():
    assert label_alert("positive", "building", 35) is None
    assert label_alert("fading", "negative", -60) is None


def test_label_alert_ignores_unknown_or_unchanged():
    assert label_alert("mixed", "mixed", 0) is None
    assert label_alert("emerging", "mixed", 0) is None
