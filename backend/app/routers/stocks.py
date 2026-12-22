import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc, or_
from sqlalchemy.orm import selectinload
from typing import Literal, Optional

from app.database import get_db
from app.models.models import Stock, StockMomentum, StockMention, StockProfile, StockNarrative
from app.schemas.schemas import (
    StockMomentumResponse,
    StockListResponse,
    StockFilingResponse,
    StockFilingListResponse,
)
from app.services.momentum import (
    get_trending_stocks_by_category,
    get_trending_stocks_by_channel,
    get_stock_mention_breakdown,
    get_stock_self_vs_external_breakdown,
    get_stock_mention_contexts,
    get_stock_mention_history,
    get_stock_momentum_extras,
    load_stock_themes,
    load_stock_summaries,
    load_source_mix,
    sentiment_to_label,
    scored_source_filter,
    FILING_SOURCE_TYPES,
    MEDIA_CHANNEL_SOURCE_TYPES,
)
from app.services import market_data
from app.services.mention_search import search_stock_mentions
from app.services.calls import get_stock_calls, get_stock_call_summary
from app.services.insiders import get_stock_insider_summary, get_stock_insider_transactions
from app.config import settings
from app.services.research import load_rsi, load_day_change, load_mention_sparklines, load_signal_history
from app.services.stories import get_stock_stories
from app.services.signals import get_stock_signals
from app.services.extraction import condense_company_description, generate_narrative_summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/stocks", tags=["stocks"])

# A stock first seen inside this window is flagged NEW in the list.
_NEW_STOCK_WINDOW = timedelta(hours=24)


async def _narrative_fields(db: AsyncSession, stock_ids: list) -> dict:
    """Themes, summary and source mix for a page of stocks, in three queries."""
    return {
        "themes": await load_stock_themes(db, stock_ids),
        "summaries": await load_stock_summaries(db, stock_ids),
        "mix": await load_source_mix(db, stock_ids),
    }


def _summary_for(stock_id, ai_summary: Optional[str], summaries: dict) -> Optional[str]:
    """Prefer generated text, fall back to a real extracted mention, else nothing.

    ai_summary is currently written by no code path, so in practice this serves
    the extracted mention today and will pick up generated summaries for free if
    one is ever produced -- without the UI changing."""
    if ai_summary and ai_summary.strip():
        return ai_summary.strip()
    return summaries.get(stock_id)


def _is_new(created_at) -> bool:
    return bool(created_at and datetime.utcnow() - created_at < _NEW_STOCK_WINDOW)


@router.get("/trending", response_model=StockListResponse)
async def get_trending_stocks(
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    min_score: float = Query(0.0),
    category: Optional[Literal["filing", "media"]] = Query(
        None, description="Filter to 'filing' (10-K/10-Q/8-K/earnings calls) or 'media' (YouTube, transcripts, etc.)"
    ),
    channel: Optional[Literal["youtube", "podcast", "news", "x"]] = Query(
        None, description="Filter to a specific media channel within the 'media' category"
    ),
    db: AsyncSession = Depends(get_db),
):
    """Return stocks sorted by momentum score, optionally scoped to one source category or channel."""
    if channel is not None:
        rows, total = await get_trending_stocks_by_channel(db, channel, limit, offset, min_score)
    elif category is not None:
        rows, total = await get_trending_stocks_by_category(db, category, limit, offset, min_score)
    else:
        rows = None

    if rows is not None:
        stock_ids = [row["parent"].id for row in rows]
        extras = await get_stock_momentum_extras(db, stock_ids)
        rsi = await load_rsi(db, stock_ids)
        day_change = await load_day_change(db, stock_ids)
        sparklines = await load_mention_sparklines(db, stock_ids)
        narrative = await _narrative_fields(db, stock_ids)
        results = [
            StockMomentumResponse(
                id=row["parent"].id,
                ticker=row["parent"].ticker,
                company_name=row["parent"].company_name,
                sector=row["parent"].sector,
                is_public=row["parent"].is_public,
                symbol_status=row["parent"].symbol_status,
                score=row["score"],
                mention_count=row["mention_count"],
                mention_count_7d=row["mention_count_7d"],
                mention_count_30d=row["mention_count_30d"],
                mention_growth_rate=row["mention_growth_rate"],
                avg_sentiment=row["avg_sentiment"],
                unique_sources=row["unique_sources"],
                ai_summary=row["ai_summary"],
                label=sentiment_to_label(row["avg_sentiment"]),
                previous_label=extras.get(row["parent"].id, {}).get("previous_label"),
                current_price=extras.get(row["parent"].id, {}).get("current_price"),
                market_cap=extras.get(row["parent"].id, {}).get("market_cap"),
                novelty_7d=row.get("novelty_7d"),
                rsi_14=rsi.get(row["parent"].id),
                day_change_pct=day_change.get(row["parent"].id),
                mention_spark_7d=sparklines.get(row["parent"].id),
                themes=narrative["themes"].get(row["parent"].id, []),
                summary=_summary_for(row["parent"].id, row["ai_summary"], narrative["summaries"]),
                source_mix=narrative["mix"].get(row["parent"].id),
                is_new=_is_new(getattr(row["parent"], "created_at", None)),
                computed_at=row["computed_at"],
            )
            for row in rows
        ]
        return {"stocks": results, "total": total}

    q = (
        select(Stock, StockMomentum)
        .join(StockMomentum, Stock.id == StockMomentum.stock_id)
        .where(StockMomentum.score >= min_score)
        .order_by(desc(StockMomentum.score))
    )

    count_q = (
        select(func.count())
        .select_from(Stock)
        .join(StockMomentum, Stock.id == StockMomentum.stock_id)
        .where(StockMomentum.score >= min_score)
    )

    total = (await db.execute(count_q)).scalar()
    rows = (await db.execute(q.offset(offset).limit(limit))).all()

    stock_ids = [stock.id for stock, _ in rows]
    rsi = await load_rsi(db, stock_ids)
    day_change = await load_day_change(db, stock_ids)
    sparklines = await load_mention_sparklines(db, stock_ids)
    narrative = await _narrative_fields(db, stock_ids)

    results = []
    for stock, momentum in rows:
        results.append(
            StockMomentumResponse(
                id=stock.id,
                ticker=stock.ticker,
                company_name=stock.company_name,
                sector=stock.sector,
                is_public=stock.is_public,
                symbol_status=stock.symbol_status,
                score=momentum.score,
                mention_count=momentum.mention_count,
                mention_count_7d=momentum.mention_count_7d,
                mention_count_30d=momentum.mention_count_30d,
                mention_growth_rate=momentum.mention_growth_rate,
                avg_sentiment=momentum.avg_sentiment,
                unique_sources=momentum.unique_sources,
                ai_summary=momentum.ai_summary,
                label=momentum.label,
                previous_label=momentum.previous_label,
                current_price=momentum.current_price,
                market_cap=momentum.market_cap,
                novelty_7d=momentum.novelty_7d,
                rsi_14=rsi.get(stock.id),
                day_change_pct=day_change.get(stock.id),
                mention_spark_7d=sparklines.get(stock.id),
                themes=narrative["themes"].get(stock.id, []),
                summary=_summary_for(stock.id, momentum.ai_summary, narrative["summaries"]),
                source_mix=narrative["mix"].get(stock.id),
                is_new=_is_new(stock.created_at),
                computed_at=momentum.computed_at,
            )
        )

    return {"stocks": results, "total": total}


@router.get("/search")
async def search_stocks(
    q: str = Query(..., min_length=1),
    limit: int = Query(8, le=20),
    db: AsyncSession = Depends(get_db),
):
    """Ticker/company-name lookup over tracked stocks, for jump-straight-to-stock search.
    Not momentum-scored (unlike /trending) so newly-ingested stocks are findable immediately."""
    pattern = f"%{q}%"
    starts_with_ticker = Stock.ticker.ilike(f"{q}%")

    stmt = (
        select(Stock)
        .where(or_(Stock.ticker.ilike(pattern), Stock.company_name.ilike(pattern)))
        .order_by(desc(starts_with_ticker), Stock.ticker)
        .limit(limit)
    )
    stocks = (await db.execute(stmt)).scalars().all()

    return {
        "stocks": [
            {"ticker": s.ticker, "company_name": s.company_name, "sector": s.sector}
            for s in stocks
        ]
    }


@router.get("/mentions/search")
async def search_mentions(
    q: str = Query(..., min_length=1, max_length=200, description='Keywords; all must match. Use "quotes" for a phrase'),
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Keyword search over mentions of every stock, newest first, each with the
    source it came from."""
    return {"query": q, "window_days": days, "mentions": await search_stock_mentions(db, q, days=days, limit=limit)}


@router.get("/{ticker}/mentions")
async def get_stock_mentions(
    ticker: str,
    limit: int = Query(20, le=100),
    category: Optional[Literal["filing", "media"]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Return recent mentions for a specific ticker, optionally scoped to one source category."""
    stock_result = await db.execute(
        select(Stock).where(Stock.ticker == ticker.upper())
    )
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        return {"mentions": [], "ticker": ticker.upper()}

    from app.models.models import Source
    from sqlalchemy import desc as _desc

    q = (
        select(StockMention, Source)
        .join(Source, StockMention.source_id == Source.id)
        .where(StockMention.stock_id == stock.id, scored_source_filter())
        .order_by(_desc(StockMention.mentioned_at))
        .limit(limit)
    )
    if category == "filing":
        q = q.where(Source.type.in_(FILING_SOURCE_TYPES))
    elif category == "media":
        q = q.where(Source.type.notin_(FILING_SOURCE_TYPES))
    rows = (await db.execute(q)).all()

    mentions = [
        {
            "source_title": src.title,
            "source_type": src.type,
            "source_channel": src.channel,
            "source_url": src.url,
            "sentiment_score": mention.sentiment_score,
            "context": mention.context,
            "mentioned_at": mention.mentioned_at,
        }
        for mention, src in rows
    ]

    return {"ticker": ticker.upper(), "company": stock.company_name, "mentions": mentions}


@router.get("/{ticker}/filings", response_model=StockFilingListResponse)
async def get_stock_filings(
    ticker: str,
    limit: int = Query(10, le=50),
    db: AsyncSession = Depends(get_db),
):
    """One row per filing/earnings document this company itself filed (not per
    mention, and not documents where the ticker was merely mentioned by someone
    else -- e.g. a supplier's 10-Q citing NVDA as a customer), newest by the
    document's actual filing/earnings date -- not when we happened to ingest it.

    Ownership is determined by source_metadata.ticker, which the SEC scanner sets
    directly at ingestion time (app/tasks/sec_scan.py) for every filing it pulls --
    not by the AI-detected self-mention flag on StockMention, which requires the
    general extraction pass to have recognized the company's own name/ticker
    within its own filing text. That works reliably for a handful of
    consumer-household names (AAPL, NVDA) but misses it for most other companies,
    which would otherwise make this section look empty for the rest of the S&P 500."""
    from app.models.models import Source

    q = (
        select(Source)
        .where(Source.type.in_(FILING_SOURCE_TYPES))
        .where(Source.source_metadata["ticker"].astext == ticker.upper())
        .order_by(desc(func.coalesce(Source.published_at, Source.created_at)))
        .limit(limit)
    )
    sources = (await db.execute(q)).scalars().all()

    filings = [StockFilingResponse.from_source(source) for source in sources]
    return {"filings": filings}


@router.get("/{ticker}/calls")
async def get_stock_calls_endpoint(
    ticker: str,
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    """Explicit buy/sell/hold/avoid/watch recommendations made about this stock,
    newest first, with the source that made each one."""
    stock_result = await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")

    return {"ticker": stock.ticker, "calls": await get_stock_calls(db, stock.id, limit=limit)}


@router.get("/{ticker}/signal-history")
async def get_stock_signal_history(
    ticker: str,
    limit: int = Query(8, le=50),
    db: AsyncSession = Depends(get_db),
):
    """Dates this stock entered each narrative stage, newest first.

    Fetched on demand by the stocks-list detail panel rather than included in
    /trending: it is one query per stock, and the list renders 100 of them."""
    stock = (await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))).scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")

    return {"ticker": stock.ticker, "history": await load_signal_history(db, stock.id, limit=limit)}


@router.get("/{ticker}/insiders")
async def get_stock_insiders_endpoint(
    ticker: str,
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    """Open-market insider purchases and sales from Form 4 filings, newest first."""
    stock_result = await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")
    return {"ticker": stock.ticker, "transactions": await get_stock_insider_transactions(db, stock.id, limit=limit)}


@router.get("/{ticker}/price-history")
async def get_stock_price_history(
    ticker: str,
    range: Literal["1mo", "3mo", "6mo", "1y", "5y"] = Query("6mo"),
    db: AsyncSession = Depends(get_db),
):
    """Daily closing prices for the stock landing page chart, fetched live from Yahoo
    Finance (kept separate from /profile so the chart can be re-ranged without re-running
    the narrative synthesis)."""
    stock_result = await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")

    points = await market_data.fetch_price_history(stock.ticker, range_=range)
    return {"ticker": stock.ticker, "range": range, "points": points}


@router.get("/{ticker}/mention-history")
async def get_stock_mention_history_endpoint(
    ticker: str,
    range: Literal["1mo", "3mo", "6mo", "1y", "5y"] = Query("6mo"),
    db: AsyncSession = Depends(get_db),
):
    """Mention count + sentiment over time, bucketed from raw mention timestamps —
    powers the narrative momentum chart so users can see when the story built up,
    not just its current snapshot."""
    stock_result = await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")

    points = await get_stock_mention_history(db, stock.id, range_=range)
    return {"ticker": stock.ticker, "range": range, "points": points}


@router.get("/{ticker}/stories")
async def get_stock_stories_endpoint(
    ticker: str,
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """The developments being covered about this stock -- each with who broke it,
    how fast it spread across outlets, and what the stock has done since."""
    stock = (await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))).scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")
    return {"ticker": stock.ticker, **(await get_stock_stories(db, stock.id, days=days, limit=limit))}


@router.get("/{ticker}/profile")
async def get_stock_profile(ticker: str, db: AsyncSession = Depends(get_db)):
    """Landing-page data for a stock: live price/fundamentals from Yahoo Finance, an
    AI-condensed company description (cached), our momentum score, and a breakdown of
    mention volume/sentiment by source category (filings vs. media)."""
    stock_result = await db.execute(select(Stock).where(Stock.ticker == ticker.upper()))
    stock = stock_result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"{ticker.upper()} is not tracked")

    market = await market_data.fetch_market_data(stock.ticker)

    description = None
    profile_result = await db.execute(select(StockProfile).where(StockProfile.stock_id == stock.id))
    profile = profile_result.scalar_one_or_none()

    if profile is not None:
        description = profile.description
    elif market and market.get("business_summary") and settings.has_openai:
        # Without a key this stays None and the page simply omits the description
        # rather than failing: everything else here comes from the database.
        try:
            description = await condense_company_description(
                stock.company_name or stock.ticker, market["business_summary"]
            )
        except Exception:
            # OpenAI down, key rejected, rate limit exhausted -- none of which are
            # reasons to fail a page whose every other number is already stored.
            logger.exception("Description generation failed for %s", stock.ticker)
        else:
            profile = StockProfile(stock_id=stock.id, description=description)
            db.add(profile)
            await db.commit()

    momentum_result = await db.execute(select(StockMomentum).where(StockMomentum.stock_id == stock.id))
    momentum = momentum_result.scalar_one_or_none()

    mention_breakdown = await get_stock_mention_breakdown(db, stock.id)
    self_vs_external_breakdown = await get_stock_self_vs_external_breakdown(db, stock.id)
    call_summary = await get_stock_call_summary(db, stock.id)
    signals = await get_stock_signals(db, stock, mention_breakdown, momentum)
    insiders = await get_stock_insider_summary(db, stock.id)

    total_mentions = mention_breakdown["filing"]["mention_count"] + mention_breakdown["media"]["mention_count"]

    narrative_summary = None
    if total_mentions > 0:
        narrative_result = await db.execute(select(StockNarrative).where(StockNarrative.stock_id == stock.id))
        narrative = narrative_result.scalar_one_or_none()

        if narrative is not None and narrative.mention_count_snapshot == total_mentions:
            narrative_summary = narrative.summary
        elif not settings.has_openai:
            # Serve a stale summary if one exists -- out of date beats absent -- and
            # otherwise leave it unset rather than erroring on a read.
            narrative_summary = narrative.summary if narrative is not None else None
        else:
            filing_contexts = await get_stock_mention_contexts(db, stock.id, "filing")
            media_contexts = await get_stock_mention_contexts(db, stock.id, "media")
            try:
                narrative_summary = await generate_narrative_summary(
                    stock.ticker,
                    stock.company_name or stock.ticker,
                    mention_breakdown["filing"]["avg_sentiment"],
                    filing_contexts,
                    mention_breakdown["media"]["avg_sentiment"],
                    media_contexts,
                )
            except Exception:
                # Serve the previous summary if there is one, stale snapshot and all,
                # but do NOT write it back: stamping it with the current mention count
                # would cache the old text as if it were current and stop it ever
                # regenerating once the API is healthy again.
                logger.exception("Narrative generation failed for %s", stock.ticker)
                narrative_summary = narrative.summary if narrative is not None else None
            else:
                if narrative is None:
                    narrative = StockNarrative(stock_id=stock.id)
                    db.add(narrative)
                narrative.summary = narrative_summary
                narrative.mention_count_snapshot = total_mentions
                await db.commit()

    return {
        "ticker": stock.ticker,
        "company_name": stock.company_name,
        "sector": stock.sector,
        "symbol_status": stock.symbol_status,
        "description": description,
        "price": {
            "open": market.get("open_price") if market else None,
            "current": market.get("current_price") if market else None,
            "currency": market.get("currency") if market else None,
        },
        "fundamentals": {
            "market_cap": market.get("market_cap") if market else None,
            "pe_ratio": market.get("pe_ratio") if market else None,
            "price_to_book": market.get("price_to_book") if market else None,
            "price_to_sales": market.get("price_to_sales") if market else None,
            # Computed from our own stored closes, not the market-data provider, so it
            # agrees with the RSI shown on the stocks table.
            "rsi_14": (await load_rsi(db, [stock.id])).get(stock.id),
        },
        "momentum_score": momentum.score if momentum else None,
        "mention_breakdown": mention_breakdown,
        "self_vs_external_breakdown": self_vs_external_breakdown,
        "narrative_summary": narrative_summary,
        "calls": call_summary,
        "signals": signals,
        "insiders": insiders,
    }
