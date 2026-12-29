import asyncio
from types import SimpleNamespace

from app.services import daily_summary as ds
from app.services import world_events as we


def _event(name="US strikes Cuba", kind="conflict", places=("United States", "Cuba"), new=True, major=True, **over):
    return {"name": name, "kind": kind, "places": list(places), "summary": "It happened.", "sectors": [],
            "sentiment": 0, "new": new, "major": major, **over}


def test_clean_events_drops_junk_and_places_never_mentioned():
    raw = [
        _event(), _event("Coup in Peru", "politics", ["Peru"]), _event(kind="gossip"), _event(name=" "), "junk",
        _event("Tariffs rise", "trade", ["US"], sentiment=500, new="yes"),
    ]
    events = we.clean_events(raw, "The US launched a strike on Cuba this morning.")
    assert [e["name"] for e in events] == ["US strikes Cuba", "Tariffs rise"]
    assert events[1]["sentiment"] == 100 and events[1]["new"] is False
    assert we.clean_events(None, "x") == []


def test_filings_and_short_posts_are_not_sent_to_the_model(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("model called")

    monkeypatch.setattr(we, "_create_with_retry", boom)
    monkeypatch.setattr(we.settings, "openai_api_key", "x")
    for kind, text in (("10-Q", "war " * 5000), ("x", "short")):
        assert asyncio.run(we.find_world_events(SimpleNamespace(type=kind), text)) == []


def test_outlets_reporting_one_strike_are_counted_together():
    rows = [("Squawk Pod", [_event()]), ("Odd Lots", [_event("Havana shipyard hit in raid")])]
    [top] = we.top_world_events(rows)
    assert top["name"] == "US strikes Cuba" and top["outlets"] == ["Odd Lots", "Squawk Pod"]


def test_different_developments_with_one_country_stay_apart():
    china = ("United States", "China")
    truce = _event("US and China extend trade truce", "trade", china)
    chips = _event("US passes AI chip export controls", "trade", china)
    bill = _event("AI chip export control bill passed", "trade", china)
    assert not we._same_event(truce, chips)
    assert we._same_event(chips, bill)


def test_only_new_events_that_are_major_or_widely_reported():
    old = _event("War in Ukraine continues", places=["Ukraine"], new=False)
    minor = _event("Vote in Chile", "politics", ["Chile"], major=False)
    assert we.top_world_events([("A", [old, minor])]) == []
    assert [e["name"] for e in we.top_world_events([("A", [minor]), ("B", [minor])])] == ["Vote in Chile"]


def test_summary_material_names_the_event_and_who_reported_it():
    world = we.top_world_events([("Squawk Pod", [_event()])])
    assert "US strikes Cuba: It happened. (reported by Squawk Pod)" in ds.build_material([], [], [], [], world=world)


def test_geopolitical_variants_share_one_theme():
    from app.tasks.processing import _get_or_create_theme

    asked = []

    class DB:
        async def execute(self, stmt):
            asked.append(list(stmt.compile().params.values()))
            return SimpleNamespace(scalar_one_or_none=lambda: "theme")

    asyncio.run(_get_or_create_theme(DB(), "Geopolitical Tensions"))
    assert asked == [["Geopolitics"]]
