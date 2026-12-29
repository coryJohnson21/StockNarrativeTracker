"""Turn a few picked sectors/tickers into a watchlist and a set of subscriptions."""
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.sp500 import find_company
from app.data.starter_feeds import GENERAL_FEEDS, STARTER_SECTORS, StarterFeed
from app.models.models import PodcastFeed, Stock, WatchlistItem
from app.services.symbols import resolve_symbols

# Same length limit as the ticker columns.
_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")


@dataclass
class OnboardingPlan:
    sectors: list[str]
    tickers: list[str]
    feeds: list[StarterFeed]


@dataclass
class OnboardingResult:
    tickers_added: list[str] = field(default_factory=list)
    tickers_existing: list[str] = field(default_factory=list)
    # Added, but Yahoo says they are not a tradeable security.
    tickers_unresolved: list[str] = field(default_factory=list)
    feeds_added: list[PodcastFeed] = field(default_factory=list)
    feeds_existing: list[str] = field(default_factory=list)


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def build_plan(sectors: list[str], tickers: list[str]) -> OnboardingPlan:
    """Resolve the picks against the starter set. Raises ValueError on an unknown
    sector, a malformed ticker, or an empty selection.

    A picked sector brings its starter tickers and shows. A picked ticker brings the
    shows for its sector, but not that sector's other tickers: those were not asked for.
    """
    by_name = {name.lower(): name for name in STARTER_SECTORS}
    picked_sectors = []
    for raw in sectors:
        name = by_name.get(raw.strip().lower())
        if name is None:
            raise ValueError(f"Unknown sector: {raw}")
        picked_sectors.append(name)
    picked_sectors = _dedupe(picked_sectors)

    picked_tickers = []
    for raw in tickers:
        ticker = raw.strip().upper().removeprefix("$")
        if not _TICKER_RE.match(ticker):
            raise ValueError(f"Invalid ticker: {raw}")
        picked_tickers.append(ticker)

    if not picked_sectors and not picked_tickers:
        raise ValueError("Pick at least one sector or ticker")

    companies = [find_company(t) for t in picked_tickers]
    feed_sectors = _dedupe(picked_sectors + [c["sector"] for c in companies if c])

    all_tickers = _dedupe(
        picked_tickers + [t for s in picked_sectors for t in STARTER_SECTORS[s]["tickers"]]
    )
    feeds_by_url = {f["url"]: f for f in GENERAL_FEEDS}
    for sector in feed_sectors:
        # .get: a refreshed constituents file could carry a sector we have no shows for.
        for feed in STARTER_SECTORS.get(sector, {"feeds": []})["feeds"]:
            feeds_by_url.setdefault(feed["url"], feed)

    return OnboardingPlan(sectors=picked_sectors, tickers=all_tickers, feeds=list(feeds_by_url.values()))


async def apply_plan(db: AsyncSession, plan: OnboardingPlan) -> OnboardingResult:
    """Add whatever is missing in one commit. Anything already on the watchlist or
    already subscribed is left alone, so running onboarding twice is harmless."""
    result = OnboardingResult()

    watched = set(
        (await db.execute(select(WatchlistItem.ticker).where(WatchlistItem.ticker.in_(plan.tickers)))).scalars()
    )
    result.tickers_existing = [t for t in plan.tickers if t in watched]
    result.tickers_added = [t for t in plan.tickers if t not in watched]

    stocks = {
        s.ticker: s
        for s in (await db.execute(select(Stock).where(Stock.ticker.in_(result.tickers_added)))).scalars()
    }

    # An S&P 500 constituent is known to be real, so only the rest need the network
    # check the watchlist endpoint makes. That keeps a sector-only setup fast.
    to_check = [
        t
        for t in result.tickers_added
        if find_company(t) is None and (t not in stocks or stocks[t].symbol_status is None)
    ]
    verdicts = await resolve_symbols(to_check) if to_check else {}

    for ticker in result.tickers_added:
        db.add(WatchlistItem(ticker=ticker))
        stock = stocks.get(ticker)
        company = find_company(ticker)
        if stock is None and company is not None:
            db.add(Stock(ticker=ticker, company_name=company["company"], sector=company["sector"]))
        elif ticker in verdicts:
            if stock is None:
                stock = Stock(ticker=ticker)
                db.add(stock)
            stock.symbol_status = verdicts[ticker]["verdict"]
        if stock is not None and stock.symbol_status in ("unknown", "mismatch"):
            result.tickers_unresolved.append(ticker)

    urls = [f["url"] for f in plan.feeds]
    subscribed = set((await db.execute(select(PodcastFeed.url).where(PodcastFeed.url.in_(urls)))).scalars())
    for feed in plan.feeds:
        if feed["url"] in subscribed:
            result.feeds_existing.append(feed["label"])
            continue
        row = PodcastFeed(id=uuid.uuid4(), **feed)
        db.add(row)
        result.feeds_added.append(row)

    await db.commit()
    return result
