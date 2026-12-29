import asyncio

import httpx
import pytest

import murmur_tools as tools


@pytest.fixture
def api(monkeypatch):
    """Serve canned responses by path, recording every request."""
    routes, seen = {}, []

    def handler(request):
        seen.append(request)
        result = routes.get(request.url.path, httpx.Response(404, json={"detail": "Not Found"}))
        if isinstance(result, Exception):
            raise result
        return result if isinstance(result, httpx.Response) else httpx.Response(200, json=result)

    monkeypatch.setenv("MURMUR_API_URL", "http://murmur.test/")
    monkeypatch.setattr(
        tools, "_client",
        lambda: httpx.AsyncClient(base_url=f"{tools.api_url()}/api", transport=httpx.MockTransport(handler)),
    )
    return routes, seen


def _dossier_routes(routes):
    base = "/api/stocks/NVDA"
    routes[f"{base}/profile"] = {"ticker": "NVDA", "narrative_summary": "Demand is strong."}
    routes[f"{base}/stories"] = {"ticker": "NVDA", "stories": [{"headline": "Earnings beat"}]}
    routes[f"{base}/mentions"] = {"ticker": "NVDA", "mentions": [{"source_url": "https://x/1"}]}
    routes[f"{base}/calls"] = {"ticker": "NVDA", "calls": []}
    routes[f"{base}/filings"] = {"filings": [{"form": "10-Q"}]}


def test_dossier_combines_every_section(api):
    routes, seen = api
    _dossier_routes(routes)
    out = asyncio.run(tools.get_stock_dossier(" $nvda ", days=14))
    assert out["profile"]["narrative_summary"] == "Demand is strong."
    assert out["stories"] == [{"headline": "Earnings beat"}]
    assert out["mentions"] == [{"source_url": "https://x/1"}]
    assert out["calls"] == [] and out["filings"] == [{"form": "10-Q"}]
    assert "unavailable" not in out
    stories = next(r for r in seen if r.url.path.endswith("/stories"))
    assert stories.url.params["days"] == "14"


def test_dossier_names_a_section_that_failed(api):
    routes, _ = api
    _dossier_routes(routes)
    routes["/api/stocks/NVDA/calls"] = httpx.Response(500, text="boom")
    out = asyncio.run(tools.get_stock_dossier("NVDA"))
    assert "calls" not in out
    assert "500" in out["unavailable"]["calls"]
    assert out["stories"]


def test_dossier_for_an_untracked_stock_says_so(api):
    routes, seen = api
    routes["/api/stocks/ZZZZ/profile"] = httpx.Response(404, json={"detail": "ZZZZ is not tracked"})
    with pytest.raises(tools.MurmurError, match="ZZZZ is not tracked"):
        asyncio.run(tools.get_stock_dossier("ZZZZ"))
    assert len(seen) == 1


@pytest.mark.parametrize("bad", ["", "..", "../watchlist", "NVDA/insiders", "NVDA?x=1", "NVIDIA CORP"])
def test_a_bad_ticker_never_reaches_the_api(api, bad):
    _, seen = api
    for call in (tools.get_stock_dossier, tools.insider_activity):
        with pytest.raises(tools.MurmurError, match="not a ticker"):
            asyncio.run(call(bad))
    assert seen == []


def test_top_stories_passes_the_window(api):
    routes, seen = api
    routes["/api/stories/feed"] = {"window_days": 2, "stories": []}
    assert asyncio.run(tools.top_stories(days=2, limit=5)) == {"window_days": 2, "stories": []}
    assert dict(seen[0].url.params) == {"days": "2", "limit": "5"}


def test_top_stories_explains_a_backend_without_the_feed(api):
    with pytest.raises(tools.MurmurError, match="Update the backend"):
        asyncio.run(tools.top_stories())


def test_search_encodes_the_query(api):
    routes, seen = api
    routes["/api/stocks/mentions/search"] = {"query": "x", "mentions": []}
    asyncio.run(tools.search_mentions('AT&T "data center"'))
    assert seen[0].url.params["q"] == 'AT&T "data center"'
    with pytest.raises(tools.MurmurError, match="keyword"):
        asyncio.run(tools.search_mentions("  "))


def test_insider_activity(api):
    routes, seen = api
    routes["/api/stocks/BRK.B/insiders"] = {"ticker": "BRK.B", "transactions": []}
    assert asyncio.run(tools.insider_activity("brk.b", limit=3))["ticker"] == "BRK.B"
    assert seen[0].url.params["limit"] == "3"


def test_watchlist_is_trimmed_and_ranked_with_unscored_last(api):
    routes, _ = api
    routes["/api/watchlist"] = {
        "items": [
            {"ticker": "NEW", "momentum_score": None, "baskets": {"news": {}}},
            {"ticker": "LOW", "momentum_score": 0.0, "baskets": {}},
            {"ticker": "TOP", "momentum_score": 80.0, "mention_spark_7d": [1, 2]},
        ]
    }
    out = asyncio.run(tools.watchlist_summary())
    assert out["count"] == 3
    assert [s["ticker"] for s in out["stocks"]] == ["TOP", "LOW", "NEW"]
    assert "baskets" not in out["stocks"][0] and "mention_spark_7d" not in out["stocks"][0]


def test_validation_errors_are_readable(api):
    routes, _ = api
    routes["/api/stories/feed"] = httpx.Response(
        422, json={"detail": [{"loc": ["query", "days"], "msg": "Input should be less than or equal to 30"}]}
    )
    with pytest.raises(tools.MurmurError, match="days: Input should be less than or equal to 30"):
        asyncio.run(tools.top_stories(days=99))


@pytest.mark.parametrize(
    "failure, message",
    [
        (httpx.ConnectError("refused"), "Could not reach Murmur at http://murmur.test"),
        (httpx.ReadTimeout("slow"), "in time"),
        (httpx.Response(200, text="<html>"), "Check MURMUR_API_URL"),
    ],
)
def test_transport_failures_are_readable(api, failure, message):
    routes, _ = api
    routes["/api/watchlist"] = failure
    with pytest.raises(tools.MurmurError, match=message):
        asyncio.run(tools.watchlist_summary())


def test_only_get_requests_are_sent(api):
    routes, seen = api
    _dossier_routes(routes)
    routes["/api/stories/feed"] = routes["/api/stocks/mentions/search"] = {}
    routes["/api/stocks/NVDA/insiders"] = {}
    routes["/api/watchlist"] = {"items": []}
    calls = {
        "get_stock_dossier": ("NVDA",), "top_stories": (), "search_mentions": ("x",),
        "insider_activity": ("NVDA",), "watchlist_summary": (),
    }
    assert {t.__name__ for t in tools.TOOLS} == set(calls)
    for tool in tools.TOOLS:
        asyncio.run(tool(*calls[tool.__name__]))
    assert {r.method for r in seen} == {"GET"}


def test_server_registers_every_tool_as_read_only():
    pytest.importorskip("mcp.server.fastmcp", reason="MCP SDK not installed")
    from server import server

    listed = asyncio.run(server.list_tools())
    assert {t.name for t in listed} == {t.__name__ for t in tools.TOOLS}
    assert all(t.annotations.readOnlyHint and t.description for t in listed)
