"""The Murmur tools themselves: plain async functions over the HTTP API, with no
dependency on the MCP SDK. server.py registers them.

Only GET requests are ever sent; there is deliberately no helper for anything else.
"""
import asyncio
import os
import re
from typing import Any, Optional

import httpx

DEFAULT_API_URL = "http://localhost:8000"
# A stock profile fetches live prices and may write a fresh AI summary first.
TIMEOUT_SECONDS = 60.0

_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,9}")

_WATCHLIST_FIELDS = (
    "ticker", "company_name", "label", "previous_label", "momentum_score", "avg_sentiment",
    "mention_count_7d", "mention_count_30d", "unique_sources", "current_price", "day_change_pct",
    "rsi_14", "symbol_status", "added_at",
)


class MurmurError(Exception):
    """A failure worded for the person asking, not a stack trace."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def api_url() -> str:
    return (os.environ.get("MURMUR_API_URL") or DEFAULT_API_URL).rstrip("/")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=f"{api_url()}/api", timeout=TIMEOUT_SECONDS)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return response.reason_phrase
    if isinstance(detail, list):  # FastAPI validation errors
        return "; ".join(f"{e.get('loc', ['?'])[-1]}: {e.get('msg')}" for e in detail)
    return str(detail)


async def _get(client: httpx.AsyncClient, path: str, **params: Any) -> dict:
    try:
        response = await client.get(path, params=params)
    except httpx.TimeoutException as exc:
        raise MurmurError(f"Murmur did not answer {path} in time.") from exc
    except httpx.RequestError as exc:
        raise MurmurError(f"Could not reach Murmur at {api_url()}. Is the backend running?") from exc
    if response.status_code != 200:
        raise MurmurError(f"Murmur returned {response.status_code} for {path}: {_detail(response)}", response.status_code)
    try:
        return response.json()
    except ValueError as exc:
        raise MurmurError(f"Murmur returned something other than JSON for {path}. Check MURMUR_API_URL.") from exc


def _ticker(value: str) -> str:
    """Normalise a ticker. It becomes part of a URL path, so nothing else gets through."""
    ticker = value.strip().lstrip("$").upper()
    if not _TICKER.fullmatch(ticker):
        raise MurmurError(f"{value!r} is not a ticker symbol. Use one like NVDA or BRK.B.")
    return ticker


async def get_stock_dossier(ticker: str, days: int = 7) -> dict:
    """Everything Murmur knows about one stock: the narrative summary, momentum score,
    sentiment by source type, signals, price and fundamentals, plus its stories from the
    last `days` days (1-365), recent mentions, buy/sell calls and SEC filings with source
    links. Start here for questions like "what is the narrative on NVDA this week?".

    The narrative summary, mentions, calls and filings are the latest available and are
    not limited to `days`; check their dates. Any section that failed to load is named
    under `unavailable`."""
    symbol = _ticker(ticker)
    base = f"/stocks/{symbol}"
    async with _client() as client:
        # First and alone: it settles whether the stock is tracked at all.
        profile = await _get(client, f"{base}/profile")
        requests = {
            "stories": _get(client, f"{base}/stories", days=days, limit=10),
            "mentions": _get(client, f"{base}/mentions", limit=15),
            "calls": _get(client, f"{base}/calls", limit=10),
            "filings": _get(client, f"{base}/filings", limit=5),
        }
        results = await asyncio.gather(*requests.values(), return_exceptions=True)

    dossier: dict = {"ticker": symbol, "stories_window_days": days, "profile": profile}
    unavailable = {}
    for name, result in zip(requests, results):
        if isinstance(result, MurmurError):
            unavailable[name] = str(result)
        elif isinstance(result, BaseException):
            raise result
        else:
            dossier[name] = result.get(name, [])
    if unavailable:
        dossier["unavailable"] = unavailable
    return dossier


async def top_stories(days: int = 3, limit: int = 10) -> dict:
    """The most important stories across all stocks with coverage in the last `days`
    days (1-30), at most `limit` (1-50). Each has a headline, takeaways, its sources, how
    many outlets carried it and how fast it spread, the stock's move since (net of SPY in
    `price.since_excess_pct`) and novelty from 0 to 1. Null means not measured."""
    async with _client() as client:
        try:
            return await _get(client, "/stories/feed", days=days, limit=limit)
        except MurmurError as exc:
            if exc.status == 404:
                raise MurmurError(
                    "This Murmur backend has no top-stories feed (GET /api/stories/feed). Update the backend.", 404
                ) from exc
            raise


async def search_mentions(query: str, days: int = 30, limit: int = 20) -> dict:
    """Search what sources said about any stock in the last `days` days (1-365), newest
    first, at most `limit` (1-100). This is keyword search, not question answering: every
    word must match the mention's text, its source's title, the company or the ticker, so
    send a few keywords ("NVDA margins") and "quote" exact phrases. If nothing matches,
    try fewer words."""
    if not query.strip():
        raise MurmurError("Give at least one keyword to search for.")
    async with _client() as client:
        return await _get(client, "/stocks/mentions/search", q=query, days=days, limit=limit)


async def insider_activity(ticker: str, limit: int = 25) -> dict:
    """Open-market purchases and sales by a company's insiders from SEC Form 4 filings,
    newest first, at most `limit` (1-200), with links to the filings. `is_10b5_1` marks
    trades under a pre-arranged plan, which say little about the insider's current view."""
    symbol = _ticker(ticker)
    async with _client() as client:
        return await _get(client, f"/stocks/{symbol}/insiders", limit=limit)


async def watchlist_summary() -> dict:
    """Every stock on the user's watchlist, highest momentum score first: score (0-100),
    signal label and the previous one, sentiment (-100 to 100), mention counts, price and
    day change. Null means Murmur has no data for it yet."""
    async with _client() as client:
        items = (await _get(client, "/watchlist"))["items"]
    rows = [{field: item.get(field) for field in _WATCHLIST_FIELDS} for item in items]
    rows.sort(key=lambda r: (r["momentum_score"] is not None, r["momentum_score"] or 0), reverse=True)
    return {"count": len(rows), "stocks": rows}


TOOLS = (get_stock_dossier, top_stories, search_mentions, insider_activity, watchlist_summary)
