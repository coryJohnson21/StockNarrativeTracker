"""A bare coin symbol must never be priced as the stock or fund that shares it."""
import asyncio

import httpx
import pytest

from app.services import market_data, symbols
from app.services.extraction import _normalize_ticker


@pytest.mark.parametrize("ticker, expected", [
    ("BTC", "BTC-USD"), ("eth", "ETH-USD"), ("BTC-USD", "BTC-USD"),
    ("BRK.B", "BRK-B"), ("NVDA", "NVDA"), ("LTC", "LTC"), ("7203.T", "7203.T"),
    ("0700.HK", "0700.HK"),
])
def test_yahoo_symbol(ticker, expected):
    assert market_data.yahoo_symbol(ticker) == expected


@pytest.mark.parametrize("raw", ["BTC", "BTC-USD", "Bitcoin"])
def test_every_spelling_of_bitcoin_lands_on_one_ticker(raw):
    assert _normalize_ticker(raw) == "BTC"


def test_history_quote_and_symbol_check_all_ask_for_the_coin(monkeypatch):
    asked = []

    def handler(request):
        asked.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(handler)))

    async def crumb(client):
        return "crumb", None

    monkeypatch.setattr(market_data, "_get_crumb", crumb)

    async def run():
        await market_data.fetch_price_history("BTC")
        await market_data.fetch_market_data("BTC")
        await symbols.resolve_symbol("BTC")

    asyncio.run(run())
    assert asked == ["BTC-USD"] * 3
