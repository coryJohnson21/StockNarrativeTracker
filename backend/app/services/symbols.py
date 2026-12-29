"""Does this extracted ticker name a real, tradeable security?

_normalize_ticker in services/extraction.py only checks *shape* -- "PJM" and "FERC"
look exactly like "NVDA". The aliases there fix symbols we have seen go wrong by
hand, one at a time. This resolves the rest against Yahoo, which is the same source
the price and momentum feeds use, so a ticker that validates here is one those feeds
can actually price.

Three outcomes, kept distinct because they want different handling:

  ok        -- resolves to an equity/ETF with a price. Track it.
  unknown   -- Yahoo has never heard of it (404). Either a private company the
               transcript named (OpenAI, Stripe) or a hallucinated symbol (LILY,
               FERC). Either way there is nothing to price.
  mismatch  -- resolves, but to something that is not a tradeable company: an
               index, a currency, an ECN quote. "AWS" hits an ECNQUOTE and "PJM"
               an unrelated ETF -- the dangerous case, because the row looks
               healthy while pointing at the wrong security. A real stock that belongs
               to a different company than the one mentioned is a mismatch too: "BYD"
               the carmaker is not Boyd Gaming.

A network failure is never a verdict. It returns None, and the caller leaves the
ticker alone rather than recording a judgement it could not make.
"""
import asyncio
import logging
import re
from typing import Literal, Optional

import httpx

from app.services.market_data import yahoo_symbol

logger = logging.getLogger(__name__)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
_HEADERS = {"User-Agent": "Mozilla/5.0"}

# Yahoo instrumentTypes that represent something a person can hold and we can price.
# ETFs count (BND, SMH are legitimately tracked despite having no market cap), and so
# does crypto -- BTC-USD carries a real price series the momentum code already uses.
# Deliberately excluded: INDEX, CURRENCY, FUTURE, and ECNQUOTE, which is what a
# hallucinated acronym like "AWS" or "XAI" resolves to.
_TRADEABLE = {"EQUITY", "ETF", "MUTUALFUND", "ADRC", "CRYPTOCURRENCY"}

# Same company under a name that shares no words with the one people use.
_KNOWN_RENAMES = frozenset({"SLB", "TRP", "HSBC", "AER", "IREN", "NXT", "NWG", "PNFP"})

_FILLER = frozenset("""inc incorporated corp corporation co company companies ltd limited plc
    holdings holding group the and of sa ag nv se class a b c common stock ordinary shares adr
    american depositary ads trust llc lp international technologies technology new""".split())
_FUND_WORDS = frozenset({"etf", "etfs", "fund", "funds", "trust", "shares", "ishares", "spdr"})


def _words(name: Optional[str]) -> list[str]:
    cleaned = re.sub(r"['\u2019.]", "", (name or "").lower())
    return re.findall(r"[a-z0-9]+", cleaned)


def is_different_company(ticker: str, company: Optional[str], listed_name: Optional[str], is_fund: bool = False) -> bool:
    """Whether a symbol's listed name clearly belongs to someone other than `company`.

    Names are messy, so this only says yes when nothing lines up; one shared word is
    enough to pass. It therefore misses near-misses such as Bio-Techne and Bio-Rad."""
    said, listed = _words(company), _words(listed_name)
    if ticker.upper() in _KNOWN_RENAMES or "".join(said) == ticker.lower().replace("-", ""):
        return False        # the "name" is just the ticker repeated: nothing to compare
    a = [w for w in said if w not in _FILLER]
    b = [w for w in listed if w not in _FILLER]
    if not a or not b:
        return False
    if is_fund and not _FUND_WORDS & set(said):
        # Funds are named after what they hold, so one shared word proves little.
        return len(set(a) & set(b)) < 2
    if set(a) & set(b) or "".join(a)[:5] == "".join(b)[:5]:
        return False
    return not "".join(b).startswith("".join(a)) and not "".join(a).startswith("".join(b))


Verdict = Literal["ok", "unknown", "mismatch"]


async def resolve_symbol(
    ticker: str, client: Optional[httpx.AsyncClient] = None, company: Optional[str] = None,
) -> Optional[dict]:
    """Look one symbol up, and check it belongs to `company` when that is known. Returns {verdict, symbol, instrument_type, price} or None
    if the lookup itself failed (timeout, rate limit, transport error)."""
    own_client = client is None
    client = client or httpx.AsyncClient()
    try:
        r = await client.get(
            CHART_URL.format(ticker=yahoo_symbol(ticker)),
            headers=_HEADERS,
            params={"range": "5d", "interval": "1d"},
            timeout=12.0,
        )
        if r.status_code == 404:
            return {"verdict": "unknown", "symbol": None, "instrument_type": None, "price": None}
        if r.status_code != 200:
            # 429s and 5xxs say nothing about the symbol, only about Yahoo.
            return None
        chart = (r.json().get("chart") or {})
        if chart.get("error"):
            code = (chart["error"] or {}).get("code", "")
            return (
                {"verdict": "unknown", "symbol": None, "instrument_type": None, "price": None}
                if "not" in str(code).lower() or "found" in str(code).lower()
                else None
            )
        results = chart.get("result") or []
        if not results:
            return {"verdict": "unknown", "symbol": None, "instrument_type": None, "price": None}
        meta = results[0].get("meta") or {}
        itype = (meta.get("instrumentType") or "").upper()
        price = meta.get("regularMarketPrice")
        verdict: Verdict = "ok" if itype in _TRADEABLE and price is not None else "mismatch"
        if verdict == "ok" and itype != "CRYPTOCURRENCY":
            names = [n for n in (meta.get("longName"), meta.get("shortName")) if n]
            fund = itype in ("ETF", "MUTUALFUND")
            if names and all(is_different_company(ticker, company, n, fund) for n in names):
                verdict = "mismatch"
        return {
            "verdict": verdict,
            "symbol": meta.get("symbol"),
            "instrument_type": itype or None,
            "price": price,
        }
    except Exception as e:  # network/parse failure -- not a verdict about the symbol
        logger.debug("symbol lookup failed for %s: %s", ticker, e)
        return None
    finally:
        if own_client:
            await client.aclose()


async def resolve_symbols(tickers: list[str], delay: float = 0.25) -> dict[str, dict]:
    """Resolve several symbols, spaced out so Yahoo does not rate-limit us. Symbols
    whose lookup failed are omitted, so callers can tell 'no verdict' from a verdict."""
    out: dict[str, dict] = {}
    async with httpx.AsyncClient() as client:
        for i, t in enumerate(tickers):
            result = await resolve_symbol(t, client)
            if result is not None:
                out[t] = result
            if i < len(tickers) - 1:
                await asyncio.sleep(delay)
    return out
