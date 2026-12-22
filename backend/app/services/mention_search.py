"""Keyword search over what sources said about stocks, across every ticker."""
import re
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Source, Stock, StockMention
from app.services.momentum import scored_source_filter

MAX_TERMS = 8
# Terms this short match whole words only: "ai" as a prefix would also find "airline".
WHOLE_WORD_MAX_CHARS = 3


def search_terms(query: str) -> list[str]:
    """Split a query into distinct lowercase terms, keeping "quoted phrases" whole."""
    terms = []
    for phrase, word in re.findall(r'"([^"]+)"|(\S+)', query.lower()):
        term = " ".join((phrase or word).split()).strip("\"'$.,;:?!()[]")
        if term and term not in terms:
            terms.append(term)
    return terms[:MAX_TERMS]


def term_pattern(term: str) -> str:
    """Postgres regex matching `term` at the start of a word (`\\m`), and through to
    its end (`\\M`) when it is short."""
    start = r"\m" if term[0].isalnum() else ""
    end = r"\M" if len(term) <= WHOLE_WORD_MAX_CHARS and term[-1].isalnum() else ""
    return start + re.escape(term) + end


def _matches(term: str):
    pattern = term_pattern(term)
    return or_(
        func.lower(Stock.ticker) == term,
        Stock.company_name.regexp_match(pattern, flags="i"),
        StockMention.context.regexp_match(pattern, flags="i"),
        Source.title.regexp_match(pattern, flags="i"),
    )


async def search_stock_mentions(
    db: AsyncSession, query: str, days: int = 30, limit: int = 20, now: Optional[datetime] = None
) -> list[dict]:
    """Mentions in the window matching every term in `query`, newest first. A term
    can match the mention's text, its source's title, the company name or the ticker."""
    terms = search_terms(query)
    if not terms:
        return []
    since = (now or datetime.utcnow()) - timedelta(days=days)
    rows = (
        await db.execute(
            select(StockMention, Source, Stock)
            .join(Source, StockMention.source_id == Source.id)
            .join(Stock, StockMention.stock_id == Stock.id)
            .where(
                StockMention.mentioned_at >= since,
                scored_source_filter(),
                *[_matches(t) for t in terms],
            )
            .order_by(desc(StockMention.mentioned_at))
            .limit(limit)
        )
    ).all()
    return [
        {
            "ticker": stock.ticker,
            "company_name": stock.company_name,
            "context": mention.context,
            "sentiment_score": mention.sentiment_score,
            "mentioned_at": mention.mentioned_at,
            "source_title": source.title,
            "source_type": source.type,
            "source_channel": source.channel,
            "source_url": source.url,
        }
        for mention, source, stock in rows
    ]
