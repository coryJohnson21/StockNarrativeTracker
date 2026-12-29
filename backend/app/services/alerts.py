"""In-app notifications. Three things raise one:

- a story starts spreading -- an event story reaches SPREAD_CHANNELS distinct
  outlets within SPREAD_WINDOW_HOURS of its first mention (any stock: a story that
  travels that fast is worth knowing about whether or not you hold it);
- the tone of a watchlist name's coverage changes (positive -> mixed, ...);
- a divergence detector in services/signals.py starts firing for a watchlist name.

Every alert carries a dedupe_key and is inserted with ON CONFLICT DO NOTHING, so the
evaluators are safe to run after every source, scan or refresh."""
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import select, func, update, desc
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import AlertEvent, Source, Stock, StockMention, StockMomentum, Story, WatchlistItem
from app.services.momentum import scored_source_filter
from app.services.stories import (
    SPREAD_CHANNELS,
    assign_mentions,
    channel_key,
    load_story_cards,
    review_story,
    spread_metrics,
)

logger = logging.getLogger(__name__)

# A story is "spreading now" only if it crossed the threshold this recently --
# processing a weeks-old podcast shouldn't announce a story that broke last month.
STORY_ALERT_FRESH_HOURS = 72
# A divergence that keeps firing is re-announced at most this often.
SIGNAL_COOLDOWN_DAYS = 14
TONE_ORDER = ("positive", "mixed", "negative")
# stock_momentum.label is a five-step sentiment scale whose cut-offs line up with the
# three tones the app shows.
LABEL_TONE = {
    "positive": "positive", "building": "positive", "mixed": "mixed", "fading": "negative", "negative": "negative",
}


# --- pure helpers -------------------------------------------------------------


def story_tone(avg_sentiment: float) -> Optional[str]:
    if avg_sentiment >= 20:
        return "Bullish"
    if avg_sentiment <= -20:
        return "Bearish"
    return None


def story_alert_severity(channel_count: int, avg_sentiment: float) -> str:
    """'alert' for a story that is either travelling widely or strongly one-sided;
    'watch' for the rest."""
    return "alert" if channel_count >= SPREAD_CHANNELS + 2 or abs(avg_sentiment) >= 40 else "watch"


def spread_phrase(first_seen: datetime, hours: Optional[float]) -> Optional[str]:
    """How long a story took to reach SPREAD_CHANNELS outlets, in words. Many
    sources only carry a publish date (it reads as midnight), so when the first
    mention is day-granular the answer is in days -- "within 14h" would be false
    precision."""
    if hours is None:
        return None
    if first_seen.hour == 0 and first_seen.minute == 0:
        days = int(hours // 24)
        return "the same day" if days == 0 else ("by the next day" if days == 1 else f"within {days} days")
    if hours < 1:
        return "within the hour"
    if hours < 24:
        return f"within {round(hours)}h"
    return f"within {round(hours / 24)} day{'s' if round(hours / 24) != 1 else ''}"


def story_alert_text(headline: str, avg_sentiment: float, first_channel: str, first_seen: datetime, channel_count: int, hours: Optional[float]) -> tuple[str, str]:
    tone = story_tone(avg_sentiment)
    title = f"{tone + ' story' if tone else 'Story'} spreading: {headline}"
    when = spread_phrase(first_seen, hours)
    detail = f"First reported by {first_channel} on {first_seen.strftime('%b %-d')}. "
    detail += f"Reached {SPREAD_CHANNELS} outlets {when}" if when else f"Carried by {channel_count} outlets"
    if when and channel_count > SPREAD_CHANNELS:
        detail += f"; {channel_count} so far"
    return title, detail + "."


def label_alert(old: str, new: str, avg_sentiment: float) -> Optional[dict]:
    """Severity and wording for a change of tone, or None when the move stays within
    one tone or involves a label outside the known scale."""
    old_tone, new_tone = LABEL_TONE.get(old), LABEL_TONE.get(new)
    if old_tone is None or new_tone is None or old_tone == new_tone:
        return None
    worse = TONE_ORDER.index(new_tone) > TONE_ORDER.index(old_tone)
    return {
        "severity": "alert" if new_tone == "negative" or "mixed" not in (old_tone, new_tone) else "watch",
        "title": f"Tone {'weakened' if worse else 'improved'}: {old_tone.capitalize()} → {new_tone.capitalize()}",
        "detail": f"Mention-weighted sentiment is now {avg_sentiment:+.0f}.",
    }


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


# --- writing --------------------------------------------------------------------


async def _insert(db: AsyncSession, **values) -> bool:
    """Insert unless an alert with the same dedupe_key exists. True if inserted."""
    stmt = (
        pg_insert(AlertEvent)
        .values(id=uuid.uuid4(), created_at=datetime.utcnow(), **values)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )
    return (await db.execute(stmt)).rowcount > 0


async def watchlist_stock_ids(db: AsyncSession) -> set:
    return {
        sid
        for (sid,) in (
            await db.execute(select(Stock.id).join(WatchlistItem, WatchlistItem.ticker == Stock.ticker))
        ).all()
    }


async def evaluate_story_alerts(
    db: AsyncSession, story_ids: Iterable, now: Optional[datetime] = None, fresh_hours: int = STORY_ALERT_FRESH_HOURS
) -> int:
    """Raise a notification for each of these stories that has just started
    spreading. Commentary stories never alert: "NVIDIA leads in AI" reaching three
    outlets is Tuesday, not news."""
    now = now or datetime.utcnow()
    raised = 0
    for story_id in story_ids:
        key = f"story:{story_id}"
        if (await db.execute(select(AlertEvent.id).where(AlertEvent.dedupe_key == key))).first():
            continue
        rows = (
            await db.execute(
                select(StockMention.mentioned_at, Source.channel, Source.type, StockMention.sentiment_score)
                .join(Source, StockMention.source_id == Source.id)
                .where(StockMention.story_id == story_id, scored_source_filter())
                .order_by(StockMention.mentioned_at)
            )
        ).all()
        spread = spread_metrics([(at, channel_key(ch, t)) for at, ch, t, _ in rows])
        if not spread or spread["crossed_at"] is None:
            continue

        story = await db.get(Story, story_id)
        if story is None:
            continue
        # Rename a story once it has spread, whether or not it's fresh enough to
        # announce: its first headline came from one mention, often the vaguest, and
        # a story that travelled is one people will read on the stock page.
        if story.reviewed_at is None:
            await review_story(db, story)
            await db.commit()
        if now - spread["crossed_at"] > timedelta(hours=fresh_hours):
            continue
        if story.kind == "commentary":
            continue

        sentiments = [s for *_, s in rows if s is not None]
        avg = sum(sentiments) / len(sentiments) if sentiments else 0.0
        title, detail = story_alert_text(
            story.headline, avg, spread["channels"][0], spread["first_seen"], spread["channel_count"], spread["hours_to_spread"]
        )
        if await _insert(
            db,
            kind="story",
            severity=story_alert_severity(spread["channel_count"], avg),
            stock_id=story.stock_id,
            story_id=story.id,
            title=title,
            detail=detail,
            metrics={
                "channel_count": spread["channel_count"],
                "mention_count": len(rows),
                "avg_sentiment": round(avg, 1),
                "hours_to_spread": spread["hours_to_spread"],
                "first_channel": spread["channels"][0],
            },
            dedupe_key=key,
            event_at=spread["crossed_at"],
        ):
            raised += 1
    await db.commit()
    return raised


async def record_label_changes(db: AsyncSession, transitions: list[tuple]) -> int:
    """Notify on signal label changes for watchlist names. `transitions` holds
    (stock_id, old_label, new_label, avg_sentiment). One alert per stock, change and
    day: a label flickering across a boundary all afternoon says it once."""
    if not transitions:
        return 0
    watched = await watchlist_stock_ids(db)
    now = datetime.utcnow()
    raised = 0
    for stock_id, old, new, avg in transitions:
        if stock_id not in watched:
            continue
        spec = label_alert(old, new, avg or 0.0)
        if spec is None:
            continue
        if await _insert(
            db,
            kind="label",
            stock_id=stock_id,
            metrics={"from": old, "to": new, "avg_sentiment": round(avg or 0.0, 1)},
            dedupe_key=f"label:{stock_id}:{old}:{new}:{now.date().isoformat()}",
            event_at=now,
            **spec,
        ):
            raised += 1
    await db.commit()
    return raised


async def evaluate_signal_alerts(db: AsyncSession, stock_ids: Optional[Iterable] = None) -> int:
    """Run the divergence detectors for watchlist names (all of them, or only those
    among `stock_ids`) and notify on any that fire, at most once per
    SIGNAL_COOLDOWN_DAYS per stock and signal."""
    # Imported here: signals pulls in momentum, which calls back into this module.
    from app.services.momentum import get_stock_mention_breakdown
    from app.services.signals import get_stock_signals

    targets = await watchlist_stock_ids(db)
    if stock_ids is not None:
        targets &= set(stock_ids)
    now = datetime.utcnow()
    raised = 0
    for stock_id in targets:
        stock = await db.get(Stock, stock_id)
        momentum = (
            await db.execute(select(StockMomentum).where(StockMomentum.stock_id == stock_id))
        ).scalar_one_or_none()
        breakdown = await get_stock_mention_breakdown(db, stock_id)
        result = await get_stock_signals(db, stock, breakdown, momentum)
        for sig in result["signals"]:
            recent = (
                await db.execute(
                    select(AlertEvent.id).where(
                        AlertEvent.stock_id == stock_id,
                        AlertEvent.kind == "signal",
                        AlertEvent.metrics["signal_title"].astext == sig["title"],
                        AlertEvent.event_at >= now - timedelta(days=SIGNAL_COOLDOWN_DAYS),
                    )
                )
            ).first()
            if recent:
                continue
            if await _insert(
                db,
                kind="signal",
                severity=sig["severity"],
                stock_id=stock_id,
                title=sig["title"],
                detail=sig["detail"],
                metrics={"signal_key": sig["key"], "signal_title": sig["title"], **sig["metrics"]},
                dedupe_key=f"signal:{stock_id}:{sig['key']}:{_slug(sig['title'])}:{now.date().isoformat()}",
                event_at=now,
            ):
                raised += 1
    await db.commit()
    return raised


async def on_source_processed(db: AsyncSession, mention_ids: list) -> dict:
    """Everything a newly processed source can trigger: its mentions join stories,
    stories that just spread are announced, and watchlist names it touched get
    their divergence detectors re-run."""
    touched = await assign_mentions(db, mention_ids)
    stories = await evaluate_story_alerts(db, touched)
    stock_ids = {
        sid for (sid,) in (await db.execute(select(StockMention.stock_id).where(StockMention.id.in_(mention_ids)))).all()
    } if mention_ids else set()
    signals = await evaluate_signal_alerts(db, stock_ids) if stock_ids else 0
    return {"stories_touched": len(touched), "story_alerts": stories, "signal_alerts": signals}


# --- reading --------------------------------------------------------------------


def _scope_filter(scope: str, watched: set):
    if scope == "watchlist":
        return AlertEvent.stock_id.in_(watched) if watched else AlertEvent.id.is_(None)
    return None


async def list_alerts(
    db: AsyncSession,
    scope: str = "all",
    kind: Optional[str] = None,
    unread_only: bool = False,
    limit: int = 50,
    before: Optional[datetime] = None,
) -> dict:
    watched = await watchlist_stock_ids(db)
    filters = []
    scoped = _scope_filter(scope, watched)
    if scoped is not None:
        filters.append(scoped)
    if kind:
        filters.append(AlertEvent.kind == kind)
    if unread_only:
        filters.append(AlertEvent.read_at.is_(None))
    if before is not None:
        filters.append(AlertEvent.event_at < before)

    query = select(AlertEvent, Stock.ticker, Stock.company_name).outerjoin(Stock, AlertEvent.stock_id == Stock.id)
    if filters:
        query = query.where(*filters)
    rows = (
        await db.execute(query.order_by(desc(AlertEvent.event_at), desc(AlertEvent.created_at)).limit(limit + 1))
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    cards = await load_story_cards(db, [a.story_id for a, *_ in rows if a.story_id], member_limit=4)
    items = [
        {
            "id": str(a.id),
            "kind": a.kind,
            "severity": a.severity,
            "title": a.title,
            "detail": a.detail,
            "metrics": a.metrics or {},
            "ticker": ticker,
            "company_name": company,
            "in_watchlist": a.stock_id in watched,
            "event_at": a.event_at,
            "created_at": a.created_at,
            "read": a.read_at is not None,
            "story": cards.get(a.story_id) if a.story_id else None,
        }
        for a, ticker, company in rows
    ]
    return {"items": items, "has_more": has_more, **(await unread_counts(db, watched))}


async def unread_counts(db: AsyncSession, watched: Optional[set] = None) -> dict:
    if watched is None:
        watched = await watchlist_stock_ids(db)
    total = (await db.execute(select(func.count(AlertEvent.id)).where(AlertEvent.read_at.is_(None)))).scalar() or 0
    mine = 0
    if watched:
        mine = (
            await db.execute(
                select(func.count(AlertEvent.id)).where(AlertEvent.read_at.is_(None), AlertEvent.stock_id.in_(watched))
            )
        ).scalar() or 0
    return {"unread": total, "unread_watchlist": mine}


async def mark_read(db: AsyncSession, alert_ids: Optional[list] = None, scope: str = "all") -> int:
    """Mark the given alerts read, or every unread alert in the scope."""
    filters = [AlertEvent.read_at.is_(None)]
    if alert_ids is not None:
        filters.append(AlertEvent.id.in_(alert_ids))
    else:
        scoped = _scope_filter(scope, await watchlist_stock_ids(db))
        if scoped is not None:
            filters.append(scoped)
    result = await db.execute(update(AlertEvent).where(*filters).values(read_at=datetime.utcnow()))
    await db.commit()
    return result.rowcount
