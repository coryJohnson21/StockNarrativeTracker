from datetime import date

import pytest

from app.services.market_calendar import (
    is_trading_day,
    market_holidays,
    previous_trading_day,
    recent_trading_days,
)


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 10, 10),  # Saturday
        date(2026, 10, 11),  # Sunday
    ],
)
def test_weekends_are_not_trading_days(day):
    assert not is_trading_day(day)


@pytest.mark.parametrize(
    "day, label",
    [
        (date(2026, 1, 1), "New Year's Day"),
        (date(2026, 1, 19), "MLK Day"),
        (date(2026, 2, 16), "Presidents' Day"),
        (date(2026, 4, 3), "Good Friday"),
        (date(2026, 5, 25), "Memorial Day"),
        (date(2026, 6, 19), "Juneteenth"),
        (date(2026, 7, 3), "Independence Day (observed)"),
        (date(2026, 9, 7), "Labor Day"),
        (date(2026, 11, 26), "Thanksgiving"),
        (date(2026, 12, 25), "Christmas"),
    ],
)
def test_market_holidays_are_not_trading_days(day, label):
    assert not is_trading_day(day), label


def test_ordinary_weekday_is_a_trading_day():
    assert is_trading_day(date(2026, 10, 9))  # a Friday


def test_half_days_still_count_as_trading_days():
    """The day after Thanksgiving and Christmas Eve close early but do trade."""
    assert is_trading_day(date(2026, 11, 27))
    assert is_trading_day(date(2026, 12, 24))


def test_good_friday_tracks_easter_across_years():
    # Good Friday is two days before Easter Sunday, so it moves every year.
    assert date(2027, 3, 26) in market_holidays(2027)
    assert date(2025, 4, 18) in market_holidays(2025)


def test_holiday_on_a_weekend_is_observed_on_an_adjacent_weekday():
    # July 4 2026 falls on a Saturday -> observed Friday July 3.
    assert date(2026, 7, 3) in market_holidays(2026)
    # Jan 1 2028 falls on a Saturday -> observed Friday Dec 31 2027, so Jan 1
    # itself is a weekend day and still not tradeable.
    assert not is_trading_day(date(2028, 1, 1))


def test_previous_trading_day_skips_the_weekend():
    # Monday Oct 12 2026 -> back to Friday Oct 9.
    assert previous_trading_day(date(2026, 10, 12)) == date(2026, 10, 9)


def test_previous_trading_day_skips_a_holiday_weekend():
    # Tuesday after Labor Day 2026 (Sep 8) -> back to Friday Sep 4.
    assert previous_trading_day(date(2026, 9, 8)) == date(2026, 9, 4)


def test_recent_trading_days_is_newest_first_and_skips_non_trading_days():
    days = recent_trading_days(date(2026, 10, 7), 5)
    assert days == [
        date(2026, 10, 7),
        date(2026, 10, 6),
        date(2026, 10, 5),
        date(2026, 10, 2),  # Oct 3-4 is a weekend
        date(2026, 10, 1),
    ]


def test_recent_trading_days_from_a_weekend_starts_at_the_prior_session():
    assert recent_trading_days(date(2026, 10, 10), 1) == [date(2026, 10, 9)]


def test_recent_trading_days_returns_exactly_the_count_requested():
    assert len(recent_trading_days(date(2026, 12, 28), 15)) == 15
