import asyncio
import json
import os
import time
from datetime import date, datetime

import httpx
import pytest

from app.services import daily_summary as ds

NOW = datetime(2026, 12, 21, 22, 0, tzinfo=ds.EASTERN)


def _points(*closes, start=17):
    return [{"date": f"2026-12-{start + i}", "close": c} for i, c in enumerate(closes)]


# --- indicators -----------------------------------------------------------------


@pytest.mark.parametrize(
    "unit, closes, value, change, direction",
    [
        ("index", (7000.0, 7070.0), "7,070", "+1.0%", 1),
        ("index", (7000.0, 6930.0), "6,930", "−1.0%", -1),
        ("index", (7000.0, 7000.1), "7,000", "+0.0%", 0),
        ("yield", (4.98, 5.01), "5.01%", "+3 bp", 1),
        ("points", (17.4, 17.0), "17.0", "−0.4", -1),
        ("dollars", (80.0, 82.0), "$82.00", "+2.5%", 1),
    ],
)
def test_indicator_reading(unit, closes, value, change, direction):
    r = ds.indicator_reading("X", unit, _points(*closes))
    assert (r["value"], r["change"], r["direction"]) == (value, change, direction)


def test_indicator_ignores_the_next_futures_session():
    r = ds.indicator_reading("Oil", "dollars", _points(80.0, 82.0, 60.0), as_of="2026-12-18")
    assert r["value"] == "$82.00" and r["date"] == "2026-12-18"
    assert r["trend"] == [80.0, 82.0]


def test_indicator_needs_two_closes():
    assert ds.indicator_reading("X", "index", _points(1.0)) is None


# --- events ---------------------------------------------------------------------


def _row(title="Core PCE", country="USD", at="2026-12-23T08:30:00-05:00", impact="High", forecast="0.2%", previous="0.3%"):
    return {"title": title, "country": country, "date": at, "impact": impact, "forecast": forecast, "previous": previous}


def test_economic_events_keep_upcoming_us_releases_that_matter():
    rows = [
        _row(),
        _row("Past", at="2026-12-21T08:30:00-05:00"),
        _row("Foreign", country="JPY"),
        _row("Minor", impact="Low"),
        _row("Unemployment Claims", impact="Low", forecast=""),
        {"title": "broken"},
        "junk",
    ]
    events = ds.economic_events(rows, NOW)
    assert [e["title"] for e in events] == ["Core PCE", "Unemployment Claims"]
    assert events[0]["detail"] == "forecast 0.2%, previous 0.3%" and events[0]["major"]
    assert events[1]["detail"] == "previous 0.3%"


@pytest.mark.parametrize(
    "title, plain", [("Final GDP q/q", "Final GDP (quarterly)"), ("New Home Sales", "New Home Sales"), ("m/m", "m/m")]
)
def test_plain_title(title, plain):
    assert ds.plain_title(title) == plain


def test_holidays():
    assert [e["date"] for e in ds.holiday_events(date(2026, 12, 21))] == ["2026-12-25"]


@pytest.mark.parametrize("day, shown", [("2026-12-21", True), ("2026-12-31", True), ("2027-01-01", False), ("2026-12-20", False)])
def test_earnings_only_within_the_window(day, shown):
    e = ds.earnings_event("MU", "Micron", {"earnings": {"earningsDate": [{"fmt": day}]}}, date(2026, 12, 21))
    assert (e is not None) == shown


def test_earnings_estimate_is_flagged_and_missing_dates_are_fine():
    cal = {"earnings": {"earningsDate": [{"fmt": "2026-12-22"}], "isEarningsDateEstimate": True}}
    assert ds.earnings_event("MU", None, cal, date(2026, 12, 21))["detail"] == "date not confirmed"
    assert ds.earnings_event("MU", None, {}, date(2026, 12, 21)) is None


def test_pick_events_keeps_major_ones_and_shows_date_order():
    def ev(d, major):
        return {"date": d, "at": None, "title": d, "major": major}

    picked = ds.pick_events([ev("2026-12-22", False), ev("2026-12-24", True), ev("2026-12-23", False)], limit=2)
    assert [e["date"] for e in picked] == ["2026-12-22", "2026-12-24"]


# --- stories --------------------------------------------------------------------


def _story(ticker="NVDA", headline="Launches a chip", kind="event", price=None, outlets=1, takeaways=()):
    return {"ticker": ticker, "company_name": ticker, "headline": headline, "kind": kind, "price": price,
            "takeaways": list(takeaways), "channel_count": outlets}


@pytest.mark.parametrize(
    "headline, day1, old",
    [
        ("Nvidia stock rallies 10% during Senate hearing", 0.9, True),
        ("Micron stock falls 10% after earnings report", -9.0, False),
        ("Revenue guidance of 10% reiterated", 0.1, False),
        ("Nvidia stock rallies during hearing", 0.1, False),
    ],
)
def test_old_price_moves_are_recognised(headline, day1, old):
    assert ds.is_old_move(headline, {"day1_pct": day1, "since_pct": day1}) is old


def test_old_move_needs_a_price_to_compare():
    assert not ds.is_old_move("Stock rallies 10%", None)


def test_pick_stories_prefers_news_and_one_per_company():
    feed = [_story("A", kind="commentary", outlets=2), _story("B"), _story("B", "Second"), _story("C")]
    assert [s["ticker"] for s in ds.pick_stories(feed)] == ["B", "C", "A"]


def test_one_shows_remark_is_not_a_big_story():
    feed = [_story("A", kind="commentary"), _story("B", kind=None), _story("C", kind=None, outlets=2)]
    assert [s["ticker"] for s in ds.pick_stories(feed)] == ["C"]
    assert ds.pick_stories(feed[:2]) == []


def test_explanation_skips_takeaways_that_only_say_it_came_up():
    empty = "Alphabet is indirectly referenced through the mention of AI advancements."
    assert ds.pick_stories([_story(takeaways=[empty, "Orders doubled."])])[0]["takeaway"] == "Orders doubled."
    assert ds.pick_stories([_story(takeaways=[empty])])[0]["takeaway"] is None


def test_explanation_skips_a_price_move_the_stock_has_not_made():
    claim = "Shares soared close to 12% despite questions about chip exports."
    flat, real = {"day1_pct": 0.4, "since_pct": 0.3}, {"day1_pct": 11.8, "since_pct": 9.0}
    assert ds.pick_stories([_story(takeaways=[claim], price=flat)])[0]["takeaway"] is None
    assert ds.pick_stories([_story(takeaways=[claim], price=real)])[0]["takeaway"] == claim


# --- headline -------------------------------------------------------------------


def _indexes(sp, nasdaq):
    return [{"label": "S&P 500", "direction": sp}, {"label": "Nasdaq", "direction": nasdaq}]


@pytest.mark.parametrize(
    "text, sp, nasdaq, expected",
    [
        ("Stocks slip ahead of Wednesday's Fed minutes.", -1, -1, "Stocks slip ahead of Wednesday's Fed minutes"),
        ("Stocks climb as chipmakers rally", -1, -1, "Stocks close lower"),
        ("Wall Street falls before jobs data", 1, 1, "Stocks close higher"),
        ("Stocks rise before jobs data", 1, -1, "Stocks close little changed or mixed"),
        ("Alphabet invests in Anthropic's IPO", -1, -1, "Alphabet invests in Anthropic's IPO"),
        ("US strikes Cuba; stocks edge lower", -1, -1, "US strikes Cuba; stocks edge lower"),
        ("US strikes Cuba as stocks climb", -1, -1, "Stocks close lower"),
        ("Chip stocks climb on export news", -1, -1, "Chip stocks climb on export news"),
        ("Markets dip before jobs data", 1, 1, "Stocks close higher"),
        ("Stocks edge higher", -1, -1, "Stocks close lower"),
        (None, 1, 1, "Stocks close higher"),
        ("word " * 30, 1, 1, "Stocks close higher"),
    ],
)
def test_headline_never_contradicts_the_indexes(text, sp, nasdaq, expected):
    assert ds.checked_headline(text, _indexes(sp, nasdaq)) == expected


def test_headline_does_not_blame_a_world_event_for_the_market():
    world = [{"name": "US launches precision strike on Cuba"}]
    down = _indexes(-1, -1)
    fixed = "US launches precision strike on Cuba; stocks close lower"
    assert ds.checked_headline("Markets dip amid US precision strike on Cuba", down, world) == fixed
    assert ds.checked_headline(fixed, down, world) == fixed
    other = "Stocks slip ahead of Wednesday's inflation report"
    assert ds.checked_headline(other, down, world) == other


def test_no_headline_without_market_data():
    assert ds.checked_headline(None, []) is None


# --- prose ----------------------------------------------------------------------


def test_grounded_drops_invented_numbers():
    material = "S&P 500: 7,349 (+0.7%) on 2026-12-21"
    assert ds.grounded(" The S&P 500 rose  0.7% to 7,349. ", material) == "The S&P 500 rose 0.7% to 7,349."
    assert ds.grounded("The S&P 500 rose 0.9%.", material) is None
    assert ds.grounded(None, material) is None


def test_grounded_drops_the_wrong_weekday():
    reading = {"label": "S&P 500", "value": "7,419", "change": "−0.2%", "date": "2026-12-28"}
    material = ds.build_material([reading], [], [], [])
    assert ds.grounded("Stocks slipped on Monday.", material)
    assert ds.grounded("Stocks slipped on Tuesday.", material) is None


def test_material_says_when_the_calendar_is_missing():
    assert "could not be checked" in ds.build_material([], [], [], [], calendar_available=False)
    assert "could not be checked" not in ds.build_material([], [], [], [])


# --- calendar copy --------------------------------------------------------------


def _calendar(monkeypatch, tmp_path, status, calls):
    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, **kw):
            calls.append(url)
            return httpx.Response(status, json=[_row()], request=httpx.Request("GET", url))

    monkeypatch.setattr(ds.httpx, "AsyncClient", Client)
    monkeypatch.setattr(ds, "_calendar_path", lambda: tmp_path / "calendar.json")


def test_calendar_is_saved_and_reused(monkeypatch, tmp_path):
    calls = []
    _calendar(monkeypatch, tmp_path, 200, calls)
    first, second = asyncio.run(ds._economic_rows()), asyncio.run(ds._economic_rows())
    assert first == second == [_row()] and len(calls) == 1


@pytest.mark.parametrize("age_hours, usable", [(12, True), (30, False)])
def test_refused_calendar_falls_back_to_a_recent_copy(monkeypatch, tmp_path, age_hours, usable):
    _calendar(monkeypatch, tmp_path, 429, [])
    path = tmp_path / "calendar.json"
    path.write_text(json.dumps([_row()]))
    then = time.time() - age_hours * 3600
    os.utime(path, (then, then))
    assert (asyncio.run(ds._economic_rows()) is not None) is usable


# --- cache ----------------------------------------------------------------------


def test_summary_is_built_once_until_it_expires(monkeypatch):
    built = []

    async def build(db):
        built.append(1)
        return {"date": datetime.now(ds.EASTERN).date().isoformat(), "indicators": [1], "overview": "x", "calendar_available": True}

    monkeypatch.setattr(ds, "build_summary", build)
    monkeypatch.setattr(ds, "_cache", {"summary": None, "expires": 0.0})

    async def run():
        monkeypatch.setattr(ds, "_lock", asyncio.Lock())
        await asyncio.gather(ds.get_daily_summary(None), ds.get_daily_summary(None))
        assert len(built) == 1
        ds._cache["expires"] = 0.0
        await ds.get_daily_summary(None)

    asyncio.run(run())
    assert len(built) == 2


def test_route_is_mounted():
    from app.main import app

    assert "/api/summary/daily" in {r.path for r in app.routes}
