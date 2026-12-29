from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.database import get_db
from app.models.models import WatchlistItem, Stock, StockMomentum
from app.schemas.schemas import WatchlistAddRequest, WatchlistItemResponse, WatchlistListResponse
from app.services.momentum import (
    get_watchlist_baskets,
    empty_basket_breakdown,
    WATCHLIST_RANGES,
    DEFAULT_WATCHLIST_RANGE,
)
from app.services.research import load_rsi, load_day_change, load_mention_sparklines
from app.services.stages import load_stage_fields
from app.services.symbols import resolve_symbol

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


def _item_response(
    item: WatchlistItem,
    stock: Optional[Stock],
    momentum: Optional[StockMomentum],
    baskets: dict,
    rsi: dict,
    day_change: dict,
    sparklines: dict,
    stages: dict,
) -> WatchlistItemResponse:
    """Assemble one row from data already loaded in bulk -- this does no I/O, which
    is what keeps the list endpoint at a fixed number of queries."""
    if stock is None:
        # On the watchlist but never ingested: no mentions, no momentum, no prices.
        # Still returned so the user sees the ticker they added rather than a silent gap.
        return WatchlistItemResponse(
            ticker=item.ticker,
            company_name=None,
            momentum_score=None,
            added_at=item.added_at,
            baskets=empty_basket_breakdown(),
        )

    return WatchlistItemResponse(
        ticker=item.ticker,
        company_name=stock.company_name,
        momentum_score=momentum.score if momentum else None,
        added_at=item.added_at,
        baskets=baskets.get(stock.id, empty_basket_breakdown()),
        label=momentum.label if momentum else None,
        previous_label=momentum.previous_label if momentum else None,
        **stages.get(stock.id, {}),
        current_price=momentum.current_price if momentum else None,
        market_cap=momentum.market_cap if momentum else None,
        rsi_14=rsi.get(stock.id),
        day_change_pct=day_change.get(stock.id),
        mention_spark_7d=sparklines.get(stock.id),
        symbol_status=stock.symbol_status,
        mention_count_7d=momentum.mention_count_7d if momentum else None,
        mention_count_30d=momentum.mention_count_30d if momentum else None,
        avg_sentiment=momentum.avg_sentiment if momentum else None,
        unique_sources=momentum.unique_sources if momentum else None,
    )


@router.get("", response_model=WatchlistListResponse)
async def list_watchlist(
    range: str = Query(DEFAULT_WATCHLIST_RANGE, pattern="^(7d|30d|all)$"),
    db: AsyncSession = Depends(get_db),
):
    """The whole watchlist in a fixed number of queries regardless of its size.

    Previously this looped per item, firing two lookups plus four basket aggregates
    each -- ~120 sequential round trips for a 20-ticker list. Now: one joined query
    for the items and their stock/momentum rows, two for the basket windows, and
    three batch loaders for RSI/day change/sparklines.
    """
    if range not in WATCHLIST_RANGES:
        range = DEFAULT_WATCHLIST_RANGE

    # Outer-joined so a ticker that was added but never ingested still comes back.
    rows = (
        await db.execute(
            select(WatchlistItem, Stock, StockMomentum)
            .outerjoin(Stock, Stock.ticker == WatchlistItem.ticker)
            .outerjoin(StockMomentum, StockMomentum.stock_id == Stock.id)
            .order_by(desc(WatchlistItem.added_at))
        )
    ).all()

    stock_ids = [stock.id for _item, stock, _m in rows if stock is not None]

    baskets = await get_watchlist_baskets(db, stock_ids, range)
    rsi = await load_rsi(db, stock_ids)
    day_change = await load_day_change(db, stock_ids)
    sparklines = await load_mention_sparklines(db, stock_ids)
    stages = await load_stage_fields(db, stock_ids)

    items = [
        _item_response(item, stock, momentum, baskets, rsi, day_change, sparklines, stages)
        for item, stock, momentum in rows
    ]
    return {"items": items, "range": range}


async def _single_item(db: AsyncSession, item: WatchlistItem, range_: str) -> WatchlistItemResponse:
    """Build the response for one freshly added item, reusing the bulk path."""
    stock = (
        await db.execute(select(Stock).where(Stock.ticker == item.ticker))
    ).scalar_one_or_none()

    if stock is None:
        return _item_response(item, None, None, {}, {}, {}, {}, {})

    momentum = (
        await db.execute(select(StockMomentum).where(StockMomentum.stock_id == stock.id))
    ).scalar_one_or_none()

    ids = [stock.id]
    return _item_response(
        item,
        stock,
        momentum,
        await get_watchlist_baskets(db, ids, range_),
        await load_rsi(db, ids),
        await load_day_change(db, ids),
        await load_mention_sparklines(db, ids),
        await load_stage_fields(db, ids),
    )


@router.post("", response_model=WatchlistItemResponse, status_code=201)
async def add_to_watchlist(
    request: WatchlistAddRequest,
    range: str = Query(DEFAULT_WATCHLIST_RANGE, pattern="^(7d|30d|all)$"),
    db: AsyncSession = Depends(get_db),
):
    """Add a ticker, verifying it resolves to a real tradeable security first.

    A symbol that does not resolve is still added -- the user may know something
    Yahoo does not, and a private company can legitimately be tracked through
    mentions alone -- but its verdict is recorded on the Stock row so the UI can
    flag it instead of leaving a permanently dead entry that looks live.
    """
    ticker = request.ticker.strip().upper()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker is required")

    existing = await db.execute(select(WatchlistItem).where(WatchlistItem.ticker == ticker))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail=f"{ticker} is already on the watchlist")

    stock = (
        await db.execute(select(Stock).where(Stock.ticker == ticker))
    ).scalar_one_or_none()

    # Only pay for the network lookup when we have no verdict on file.
    if stock is None or stock.symbol_status is None:
        resolved = await resolve_symbol(ticker)
        if resolved is not None:
            if stock is None:
                stock = Stock(ticker=ticker, symbol_status=resolved["verdict"])
                db.add(stock)
            else:
                stock.symbol_status = resolved["verdict"]

    item = WatchlistItem(ticker=ticker)
    db.add(item)
    await db.commit()
    await db.refresh(item)

    return await _single_item(db, item, range)


@router.delete("/{ticker}", status_code=204)
async def remove_from_watchlist(ticker: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WatchlistItem).where(WatchlistItem.ticker == ticker.upper()))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Ticker not on watchlist")
    await db.delete(item)
    await db.commit()
    return Response(status_code=204)
