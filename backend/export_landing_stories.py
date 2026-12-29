"""Print the past stories shown on the public landing page, as JSON.

The stories and their short headlines are picked by hand below; every number is
read from the database. Returns run from the last close before the story broke to
HORIZON trading days later, net of SPY. Read-only. To refresh the page:

    docker compose exec -T backend python export_landing_stories.py > frontend/src/components/landing/stories.json
"""
import asyncio
import json
from datetime import timedelta

from sqlalchemy import String, cast, func, select

from app.database import AsyncSessionLocal
from app.models.models import MomentumSnapshot, Source, Stock, StockMention
from app.services.momentum import scored_source_filter
from app.services.research import BENCHMARK_TICKER, load_price_series
from app.services.stories import _base_index

HORIZON = 20
LEAD_DAYS = 10

# (story id, headline, chart tab). Choose misses as well as beats: about four in ten
# of the widely covered stories beat SPY, and the page shouldn't suggest otherwise.
STORIES = [
    ("bd98e0a3", "Alphabet's TPUs seen as a rival to Nvidia", "Custom silicon"),
    ("504cf190", "Oracle projects a return to positive free cash flow", "AI cash flow"),
    ("633d618b", "Apple posts record fourth-quarter revenue", "Record quarter"),
    ("378dc1f9", "Palantir reports 96% revenue growth, raises guidance", None),
    ("dbdb329a", "Amazon misses earnings and revenue estimates", None),
    ("35704dd9", "Intel issues weak guidance on a PC slowdown", None),
    ("3fdd8d20", "AMD reports 45% revenue growth", None),
    ("704ce727", "JPMorgan hit by online banking outages", None),
    ("8174dce1", "Alphabet misses on search revenue", None),
]


def pct(series, base: int, i: int) -> float:
    return (series.closes[i] / series.closes[base] - 1) * 100


async def main() -> None:
    out = []
    async with AsyncSessionLocal() as db:
        spy_id = (await db.execute(select(Stock.id).where(Stock.ticker == BENCHMARK_TICKER))).scalar_one()
        spy = (await load_price_series(db, [spy_id]))[spy_id]
        for prefix, headline, tab in STORIES:
            members = (await db.execute(
                select(Stock.id, Stock.ticker, StockMention.mentioned_at, Source.channel, Source.type)
                .join(StockMention, StockMention.stock_id == Stock.id)
                .join(Source, Source.id == StockMention.source_id)
                .where(func.left(cast(StockMention.story_id, String), 8) == prefix,
                       scored_source_filter())
                .order_by(StockMention.mentioned_at)
            )).all()
            stock_id, ticker, first_seen, _, kind = members[0]
            broke = first_seen.date()
            prices = (await load_price_series(db, [stock_id]))[stock_id]
            base = _base_index(prices, broke)
            end = base + HORIZON

            def excess(i: int) -> float:
                day = prices.dates[i]
                return round(pct(prices, base, i) - pct(spy, spy.dates.index(prices.dates[base]), spy.dates.index(day)), 1)

            momentum = (await db.execute(
                select(MomentumSnapshot.score)
                .where(MomentumSnapshot.stock_id == stock_id, MomentumSnapshot.date <= broke)
                .order_by(MomentumSnapshot.date.desc()).limit(1)
            )).scalar_one_or_none()
            row = {
                "ticker": ticker,
                "headline": headline,
                "source": kind,
                "date": broke.isoformat(),
                "outlets": len({m.channel for m in members}),
                "momentum": round(momentum) if momentum is not None else None,
                "excess": excess(end),
            }
            if tab:
                stamps = (await db.execute(
                    select(StockMention.mentioned_at).join(Source, Source.id == StockMention.source_id)
                    .where(StockMention.stock_id == stock_id, scored_source_filter())
                )).scalars().all()
                days = [s.date() for s in stamps if s]
                row["tab"] = tab
                row["series"] = [
                    {
                        "date": prices.dates[i].isoformat(),
                        "excess": excess(i),
                        "mentions": sum(prices.dates[i] - timedelta(days=7) < d <= prices.dates[i] for d in days),
                    }
                    for i in range(base - LEAD_DAYS, end + 1)
                ]
            out.append(row)
    print(json.dumps({"horizon": HORIZON, "lead": LEAD_DAYS, "stories": out}, indent=1))


asyncio.run(main())
