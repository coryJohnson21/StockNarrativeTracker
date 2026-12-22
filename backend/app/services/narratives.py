"""Ten sources repeating the same headline is one signal, not ten. Embed each
mention's context and measure how new it is relative to what was already said
about the stock. (Grouping mentions into stories lives in services/stories.py.)"""
import logging
import math
from datetime import datetime, timedelta
from typing import Optional, Sequence

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Source, StockMention
from app.services.embeddings import generate_embeddings
from app.services.momentum import scored_source_filter

logger = logging.getLogger(__name__)

NOVELTY_LOOKBACK_DAYS = 30


# --- pure helpers -------------------------------------------------------------


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def novelty_from_max_similarity(max_similarity: Optional[float]) -> Optional[float]:
    """1 - similarity to the closest prior mention, clamped. None when there is
    nothing to compare against (the first thing ever said about a stock isn't
    'novel', it's unmeasured)."""
    if max_similarity is None:
        return None
    return round(min(max(1.0 - max_similarity, 0.0), 1.0), 4)


# --- database ------------------------------------------------------------------


async def prior_max_similarity(
    db: AsyncSession, stock_id, source_id, mentioned_at: datetime, embedding: Sequence[float]
) -> Optional[float]:
    """Highest cosine similarity between this embedding and any other source's
    mention of the same stock in the preceding lookback window."""
    since = mentioned_at - timedelta(days=NOVELTY_LOOKBACK_DAYS)
    row = await db.execute(
        select(func.max(1 - StockMention.embedding.cosine_distance(list(embedding))))
        .join(Source, StockMention.source_id == Source.id)
        .where(
            StockMention.stock_id == stock_id,
            StockMention.source_id != source_id,
            StockMention.embedding.isnot(None),
            StockMention.mentioned_at >= since,
            StockMention.mentioned_at < mentioned_at,
            scored_source_filter(),
        )
    )
    value = row.scalar()
    return float(value) if value is not None else None


async def embed_and_score_mentions(db: AsyncSession, mentions: list[StockMention]) -> int:
    """Embed the contexts of freshly stored mentions and compute each one's novelty
    against earlier mentions. Mentions must already be flushed."""
    targets = [m for m in mentions if m.context and m.context.strip()]
    if not targets:
        return 0
    vectors = await generate_embeddings([m.context for m in targets])
    for m, vec in zip(targets, vectors):
        m.embedding = vec
    await db.flush()
    for m in targets:
        m.novelty = novelty_from_max_similarity(
            await prior_max_similarity(db, m.stock_id, m.source_id, m.mentioned_at, m.embedding)
        )
    return len(targets)


async def backfill_mention_embeddings(db: AsyncSession, batch_size: int = 200) -> dict:
    """Embed every mention that has a context but no embedding, oldest first, then
    fill in novelty for anything embedded but unscored -- also oldest first, so each
    mention is compared only against what came before it."""
    embedded = 0
    while True:
        batch = (
            await db.execute(
                select(StockMention)
                .where(StockMention.embedding.is_(None), StockMention.context.isnot(None), StockMention.context != "")
                .order_by(StockMention.mentioned_at)
                .limit(batch_size)
            )
        ).scalars().all()
        if not batch:
            break
        vectors = await generate_embeddings([m.context for m in batch])
        for m, vec in zip(batch, vectors):
            m.embedding = vec
        await db.commit()
        embedded += len(batch)

    scored = 0
    unscored = (
        await db.execute(
            select(StockMention)
            .where(StockMention.embedding.isnot(None), StockMention.novelty.is_(None))
            .order_by(StockMention.mentioned_at)
        )
    ).scalars().all()
    for i, m in enumerate(unscored, 1):
        sim = await prior_max_similarity(db, m.stock_id, m.source_id, m.mentioned_at, m.embedding)
        m.novelty = novelty_from_max_similarity(sim)
        if m.novelty is None:
            m.novelty = 1.0  # first word on the stock in its window: mark measured, fully new
        scored += 1
        if i % 500 == 0:
            await db.commit()
    await db.commit()
    return {"embedded": embedded, "scored": scored}
