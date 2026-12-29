"""A ticker that exists but belongs to someone else must not lend them its price."""
import asyncio
from datetime import date, datetime

import httpx
import pytest

from app.services.extraction import _normalize_ticker
from app.services.research import last_closed_session
from app.services.symbols import is_different_company, resolve_symbol


@pytest.mark.parametrize("ticker, company, listed, fund, different", [
    ("BYD", "BYD Company Limited", "Boyd Gaming Corporation", False, True),
    ("PARA", "Paramount Global", "Parabolic Technologies, Inc.", False, True),
    ("FAN", "FanDuel", "First Trust Global Wind Energy ETF", True, True),
    ("BTC", "Bitcoin", "Grayscale Bitcoin Mini Trust ETF", True, True),
    ("NVDA", "NVIDIA", "NVIDIA Corporation", False, False),
    ("SMCI", "Supermicro", "Super Micro Computer, Inc.", False, False),
    ("SMH", "VanEck Semiconductor ETF", "VanEck Semiconductor ETF", True, False),
    ("CRWV", "CRWV", "CoreWeave, Inc.", False, False),
    ("SLB", "Schlumberger Limited", "SLB N.V.", False, False),
    ("NVDA", None, "NVIDIA Corporation", False, False),
])
def test_is_different_company(ticker, company, listed, fund, different):
    assert is_different_company(ticker, company, listed, fund) is different


def _resolve(company, name="Boyd Gaming Corporation"):
    meta = {"symbol": "BYD", "instrumentType": "EQUITY", "regularMarketPrice": 78.0, "longName": name}
    body = {"chart": {"result": [{"meta": meta}], "error": None}}

    async def run():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            return await resolve_symbol("BYD", client, company)

    return asyncio.run(run())["verdict"]


def test_resolve_symbol_compares_the_company_when_it_is_known():
    assert _resolve("BYD Company Limited") == "mismatch"
    assert _resolve("Boyd Gaming") == "ok"
    assert _resolve(None) == "ok"


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 12, 29, 23, 0), date(2026, 12, 29)),    # Tuesday, after the close
    (datetime(2026, 12, 29, 15, 0), date(2026, 12, 28)),    # Tuesday, market open
    (datetime(2026, 12, 28, 15, 0), date(2026, 12, 25)),    # Monday looks back to Friday
    (datetime(2026, 12, 27, 23, 0), date(2026, 12, 25)),    # Sunday
])
def test_last_closed_session(now, expected):
    assert last_closed_session(now) == expected


def test_clearly_wrong_symbols_are_redirected_but_shared_ones_are_not():
    assert _normalize_ticker("PARA") == "PSKY"
    assert _normalize_ticker("palo") == "PANW"
    assert _normalize_ticker("BYD") == "BYD"
