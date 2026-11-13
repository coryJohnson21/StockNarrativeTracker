"""Daily AI recap of what the tracked X feeds said on one trading day.

Built from the per-post extractions already in the database (summaries, stock
mentions with their context and sentiment, explicit calls), not by re-reading the
posts from X -- so generating a digest costs one OpenAI call and no X reads.

Cached in x_daily_digests keyed by date. Regenerated only when asked, so a day's
recap stays stable once written.
"""
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

import openai

from app.config import settings
from app.models.models import (
    Source, Stock, StockMention, StockCall, XDailyDigest,
)
from app.services.extraction import _create_with_retry
from app.services.market_calendar import is_trading_day

logger = logging.getLogger(__name__)

# Enough context for a rich recap without pushing the prompt into the tens of
# thousands of tokens on a heavy news day.
MAX_POST_SUMMARIES = 120
MAX_MENTIONS = 150
MAX_CALLS = 40
TOP_TICKERS_IN_DIGEST = 12


DIGEST_PROMPT = """You are a senior markets analyst writing the end-of-day recap for {day}.

Below is everything {n_posts} posts from tracked X/Twitter financial accounts said that
day, already distilled: each post's summary, every stock mention with its context and
sentiment (-100 to +100), and any explicit buy/sell calls.

ACCOUNTS TRACKED: {accounts}

MOST-MENTIONED TICKERS: {tickers}

POST SUMMARIES:
{summaries}

STOCK MENTIONS (ticker | sentiment | what was said):
{mentions}

EXPLICIT CALLS:
{calls}

Write 3-4 paragraphs of flowing prose recapping the day. Requirements:

- Lead with the single biggest story of the day and why it mattered to markets.
- Name specific tickers and the specific claims, numbers, price moves, upgrades,
  downgrades or catalysts attached to them. "NVDA was discussed" is useless;
  "NVDA drew the heaviest options flow at 2.9M contracts while Goldman upgraded
  PLTR to Buy" is the register to write in.
- Cover the themes that ran through the day (AI capex, rate expectations, crypto
  risk-off, M&A, whatever actually appeared) and which names sat inside them.
- Note genuine disagreement between accounts when it appears, and flag anything
  that read as a notable call rather than reporting.
- Close with what to watch next, only if the posts actually point somewhere.

Rules:
- Ground every claim in the material above. Do not add outside knowledge, and do
  not invent numbers, price levels or events that are not present.
- If the day was thin or mostly chatter, say so plainly and keep it short rather
  than padding to fill four paragraphs.
- Plain prose. No bullet points, no headers, no markdown.
"""


def _window(day: date) -> tuple[datetime, datetime]:
    return datetime.combine(day, time.min), datetime.combine(day, time.max)


async def gather_day_material(db: AsyncSession, day: date) -> dict:
    """Everything the prompt needs for one day, pulled from stored extractions."""
    start, end = _window(day)
    # X gives real publish times, so published_at is the right clock here; fall back
    # to created_at for any row that somehow lacks one.
    when = func.coalesce(Source.published_at, Source.created_at)

    sources = (
        await db.execute(
            select(Source)
            .where(Source.type == "x", when >= start, when <= end)
            .order_by(when)
        )
    ).scalars().all()

    summaries, accounts = [], set()
    for s in sources:
        meta = s.source_metadata or {}
        if s.channel:
            accounts.add(s.channel)
        text = meta.get("summary") or s.title
        if text:
            summaries.append(f"[{s.channel or 'X'}] {text}")

    mention_rows = (
        await db.execute(
            select(Stock.ticker, StockMention.sentiment_score, StockMention.context, Source.channel)
            .join(Source, StockMention.source_id == Source.id)
            .join(Stock, StockMention.stock_id == Stock.id)
            .where(Source.type == "x", when >= start, when <= end)
            .order_by(desc(func.abs(StockMention.sentiment_score)))
        )
    ).all()

    call_rows = (
        await db.execute(
            select(Stock.ticker, StockCall.call, StockCall.price_target,
                   StockCall.reasoning, Source.channel)
            .join(Source, StockCall.source_id == Source.id)
            .join(Stock, StockCall.stock_id == Stock.id)
            .where(Source.type == "x", when >= start, when <= end)
        )
    ).all()

    counts: dict = {}
    for t, *_ in mention_rows:
        counts[t] = counts.get(t, 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:TOP_TICKERS_IN_DIGEST]

    return {
        "sources": sources,
        "summaries": summaries,
        "accounts": sorted(accounts),
        "mentions": mention_rows,
        "calls": call_rows,
        "top_tickers": [{"ticker": t, "mention_count": c} for t, c in top],
    }


async def generate_digest(db: AsyncSession, day: date, *, force: bool = False) -> XDailyDigest | None:
    """Write (or rewrite) one trading day's recap. Returns None when the day is not
    a trading day, has no posts, or OpenAI is not configured."""
    if not is_trading_day(day):
        return None

    existing = (
        await db.execute(select(XDailyDigest).where(XDailyDigest.digest_date == day))
    ).scalar_one_or_none()
    if existing is not None and not force:
        return existing

    material = await gather_day_material(db, day)
    if not material["sources"]:
        return None
    if not settings.has_openai:
        logger.info("X digest for %s skipped: no OpenAI key", day)
        return None

    mentions_block = "\n".join(
        f"{t} | {int(s or 0):+d} | {(c or '').strip()[:220]} ({ch})"
        for t, s, c, ch in material["mentions"][:MAX_MENTIONS]
    ) or "(no stock mentions extracted)"

    calls_block = "\n".join(
        f"{t}: {call.upper()}"
        + (f" target {pt:g}" if pt else "")
        + (f" -- {(reason or '').strip()[:180]}" if reason else "")
        + f" ({ch})"
        for t, call, pt, reason, ch in material["calls"][:MAX_CALLS]
    ) or "(no explicit calls)"

    tickers_line = ", ".join(
        f"{t['ticker']} ({t['mention_count']})" for t in material["top_tickers"]
    ) or "(none)"

    prompt = DIGEST_PROMPT.format(
        day=day.strftime("%A, %B %-d, %Y"),
        n_posts=len(material["sources"]),
        accounts=", ".join(material["accounts"]) or "(unknown)",
        tickers=tickers_line,
        summaries="\n".join(f"- {s}" for s in material["summaries"][:MAX_POST_SUMMARIES]),
        mentions=mentions_block,
        calls=calls_block,
    )

    client = openai.AsyncOpenAI(api_key=settings.openai_api_key)
    response = await _create_with_retry(
        client,
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        # 3-4 paragraphs of prose; generous so a busy day is not cut mid-sentence.
        max_tokens=1600,
    )
    summary = (response.choices[0].message.content or "").strip()
    if not summary:
        return None

    if existing is None:
        existing = XDailyDigest(digest_date=day)
        db.add(existing)
    existing.summary = summary
    existing.post_count = len(material["sources"])
    existing.mention_count = len(material["mentions"])
    existing.top_tickers = material["top_tickers"]
    existing.generated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(existing)
    logger.info("X digest written for %s (%d posts)", day, existing.post_count)
    return existing


async def backfill_digests(db: AsyncSession, days: int = 5, *, force: bool = False) -> dict:
    """Generate recaps for the last `days` trading days that have posts."""
    written, skipped = [], []
    cur = date.today()
    seen = 0
    while seen < days:
        if is_trading_day(cur):
            seen += 1
            try:
                d = await generate_digest(db, cur, force=force)
                (written if d is not None else skipped).append(cur.isoformat())
            except Exception:
                logger.exception("X digest failed for %s", cur)
                skipped.append(cur.isoformat())
        cur -= timedelta(days=1)
    return {"written": written, "skipped": skipped}
