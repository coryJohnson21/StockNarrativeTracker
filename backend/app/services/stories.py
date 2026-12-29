"""A story is one underlying development about a stock -- an earnings report, a CEO
leaving, a deal -- and every mention of it, from whichever outlet. Grouping
coverage this way answers what a mention count can't: who broke it, how fast it
spread, and what the stock did after.

Matching is two-stage because embeddings alone can't draw the line. Measured on
NVDA's November coverage, mentions of the same CEO scandal had a median pairwise
similarity of 0.64, while unrelated generic mentions ("NVIDIA leads in AI") reached
0.77 at the 90th percentile -- the same company in the same register looks alike
whatever happened. So a mention joins a recent story outright only when it is very
close to that story's centroid (STORY_MATCH_THRESHOLD); otherwise a small model
decides whether it is the same development as one of the stock's open stories, and
names a new story when it is not."""
import bisect
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Optional, Sequence

import openai
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.models import Source, Stock, StockMention, StockMomentum, Story
from app.services.extraction import _create_with_retry
from app.services.momentum import scored_source_filter
from app.services.narratives import cosine_similarity
from app.services.research import BENCHMARK_TICKER, PriceSeries, load_price_series
from app.services.speakers import speaker_payload

logger = logging.getLogger(__name__)

# Similarity to a story's centroid at which a mention joins it without asking the
# model. High on purpose: below it the model decides, and a wrong automatic merge
# is worse than one extra cheap call.
STORY_MATCH_THRESHOLD = 0.75
# A story with no mention for this long is closed; the next mention about the same
# thing starts a new story rather than reviving one from weeks ago.
STORY_GAP_DAYS = 7
# Open stories shown to the model per decision, newest activity first.
MAX_CANDIDATES = 25
# A story "spreads" when this many distinct outlets carry it within the window of
# its first mention. Outlets, not mentions: a subreddit or an X account counts
# once however many times it posts.
SPREAD_CHANNELS = 3
SPREAD_WINDOW_HOURS = 72
# Matching and naming are short classification calls, made for every mention that
# doesn't clear the embedding threshold -- the small model is plenty and costs a
# fraction of a cent each.
STORY_MODEL = "gpt-4o-mini"
# Furthest a "close before the story" may sit from the day it broke before the
# price series is treated as having a gap there.
MAX_BASE_GAP_DAYS = 5
HEADLINE_MAX_CHARS = 140

# The cross-stock feed. The pool is the most widely carried stories in the window,
# fully loaded so they can be ranked on spread, price and novelty.
FEED_POOL = 100
FEED_TAKEAWAYS = 2
FEED_SOURCES = 10
# Share of a context's words already in the headline or another takeaway at which
# it adds nothing.
TAKEAWAY_OVERLAP = 0.7
# Outlets, and percentage points against SPY, at which those parts of the
# importance score max out.
FEED_FULL_CHANNELS = 6
FEED_FULL_MOVE_PCT = 5.0
FEED_HALF_LIFE_DAYS = 2.0
# Opinion with no new fact ranks below a development with similar numbers.
FEED_COMMENTARY_WEIGHT = 0.7


# --- pure helpers -------------------------------------------------------------


def channel_key(channel: Optional[str], source_type: Optional[str]) -> str:
    """The outlet a mention came from: the podcast, YouTube channel, subreddit or X
    account, falling back to the source type when no channel was recorded."""
    return (channel or "").strip() or (source_type or "unknown")


def update_centroid(centroid: Sequence[float], n: int, embedding: Sequence[float]) -> list[float]:
    """Running mean of `n` vectors with one more added."""
    return [(float(c) * n + float(x)) / (n + 1) for c, x in zip(centroid, embedding)]


def best_match(embedding: Sequence[float], centroids: list[Sequence[float]], threshold: float = STORY_MATCH_THRESHOLD) -> Optional[int]:
    """Index of the most similar centroid at or above the threshold, else None."""
    best, best_sim = None, threshold
    for i, c in enumerate(centroids):
        sim = cosine_similarity(embedding, c)
        if sim >= best_sim:
            best, best_sim = i, sim
    return best


def clean_headline(raw) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    text = re.sub(r"\s+", " ", raw).strip().strip("\"'").strip()
    text = text.rstrip(".").strip()
    if not text:
        return None
    if len(text) > HEADLINE_MAX_CHARS:
        text = text[: HEADLINE_MAX_CHARS - 1].rstrip() + "…"
    return text


def fallback_headline(context: Optional[str]) -> str:
    """A headline from the first mention's own context, for when no model is
    available: its first sentence, trimmed."""
    text = re.sub(r"\s+", " ", context or "").strip()
    if not text:
        return "Untitled story"
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return clean_headline(first) or "Untitled story"


def parse_story_verdict(raw: str, n_candidates: int) -> Optional[dict]:
    """Read the model's {"match", "headline", "kind"} answer. `match` comes back as
    the 1-based number of a listed story and is returned as a 0-based index; a
    number outside the list counts as no match rather than a guess."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    match = data.get("match")
    index = None
    if isinstance(match, str) and match.strip().isdigit():
        match = int(match.strip())
    if isinstance(match, (int, float)) and not isinstance(match, bool):
        i = int(match) - 1
        if 0 <= i < n_candidates:
            index = i

    kind = data.get("kind")
    return {
        "match": index,
        "headline": clean_headline(data.get("headline")),
        "kind": kind if kind in ("event", "commentary") else None,
    }


def spread_metrics(
    members: list[tuple[datetime, str]],
    channels_needed: int = SPREAD_CHANNELS,
    window_hours: int = SPREAD_WINDOW_HOURS,
) -> Optional[dict]:
    """How a story travelled, from its members' (timestamp, outlet) pairs in
    chronological order. `crossed_at` is when the `channels_needed`-th distinct
    outlet picked it up -- only if that happened within `window_hours` of the first
    mention; a story that took a month to reach three outlets didn't spread."""
    if not members:
        return None
    first = members[0][0]
    window = timedelta(hours=window_hours)
    seen: list[str] = []
    crossed_at = None
    last_joined = first
    for at, channel in members:
        if channel in seen:
            continue
        seen.append(channel)
        last_joined = at
        if len(seen) == channels_needed and at - first <= window:
            crossed_at = at
    return {
        "first_seen": first,
        "last_seen": members[-1][0],
        "channels": seen,
        "channel_count": len(seen),
        "crossed_at": crossed_at,
        "hours_to_spread": round((crossed_at - first).total_seconds() / 3600, 1) if crossed_at else None,
        # How long it took to reach all of `channels`: "4 channels in 6h".
        "spread_hours": round((last_joined - first).total_seconds() / 3600, 1) if len(seen) > 1 else None,
        "mentions_24h": sum(1 for at, _ in members if at - first <= timedelta(hours=24)),
    }


def _base_index(series: PriceSeries, day: date) -> Optional[int]:
    """Index of the last close strictly before `day`, or None across a data gap."""
    i = bisect.bisect_left(series.dates, day) - 1
    if i < 0 or (day - series.dates[i]).days > MAX_BASE_GAP_DAYS or series.closes[i] <= 0:
        return None
    return i


def price_reaction(series: Optional[PriceSeries], bench: Optional[PriceSeries], first_seen: date) -> Optional[dict]:
    """What the stock did after a story broke: from the last close before the first
    mention to the first close after it (the immediate reaction) and to the latest
    close held (where it stands now), plus that move net of SPY over the same dates.

    Source timestamps are often day-granular (a YouTube publish date reads as
    midnight), so the "first close after" is the close of the day it broke. That
    can include a few hours before the news; it's the honest resolution of the data."""
    if series is None or len(series) == 0:
        return None
    i = _base_index(series, first_seen)
    if i is None:
        return None
    base = series.closes[i]
    last = len(series) - 1
    out = {
        "base_date": series.dates[i].isoformat(),
        "as_of": series.dates[last].isoformat(),
        "trading_days": last - i,
        "day1_pct": None,
        "since_pct": None,
        "since_excess_pct": None,
    }
    if last == i:
        return out
    out["day1_pct"] = round((series.closes[i + 1] / base - 1) * 100, 2)
    since = series.closes[last] / base - 1
    out["since_pct"] = round(since * 100, 2)

    if bench is not None and len(bench):
        j = _base_index(bench, first_seen)
        k = bisect.bisect_right(bench.dates, series.dates[last]) - 1
        if j is not None and k > j:
            out["since_excess_pct"] = round((since - (bench.closes[k] / bench.closes[j] - 1)) * 100, 2)
    return out


def _words(text: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def pick_takeaways(headline: str, members: list[dict], limit: int = FEED_TAKEAWAYS) -> list[str]:
    """Up to `limit` things said about the story that its headline doesn't already
    say, quoted from its members' extracted contexts. Each comes from a different
    outlet where possible. Returns fewer when coverage only repeats itself."""
    known = [_words(headline)]
    picked: list[str] = []
    outlets: set[str] = set()
    for new_outlets_only in (True, False):
        for m in members:
            if len(picked) == limit:
                return picked
            text = re.sub(r"\s+", " ", m["context"] or "").strip()
            words = _words(text)
            if not words or (new_outlets_only and m["channel"] in outlets):
                continue
            if any(len(words & k) / len(words) >= TAKEAWAY_OVERLAP for k in known):
                continue
            picked.append(text)
            known.append(words)
            outlets.add(m["channel"])
    return picked


def list_sources(members: list[dict], limit: int = FEED_SOURCES) -> list[dict]:
    """The distinct sources behind a story, earliest first."""
    out: dict = {}
    for m in members:
        key = m["url"] or (m["title"], m["channel"])
        out.setdefault(key, {k: m[k] for k in ("title", "channel", "type", "url", "mentioned_at")})
    return list(out.values())[:limit]


def importance(card: dict, window_channels: int, now: datetime) -> float:
    """0-100: how much a story deserves the top of the feed. Breadth counts only
    outlets active in the feed's window, so a long-running story ranks on what it
    is doing now. The weights are editorial judgement, not fitted to returns."""
    breadth = min(max(window_channels - 1, 0) / (FEED_FULL_CHANNELS - 1), 1.0)
    hours = card["hours_to_spread"]
    speed = max(1 - hours / SPREAD_WINDOW_HOURS, 0.0) if hours is not None else 0.0
    excess = (card["price"] or {}).get("since_excess_pct")
    move = min(abs(excess or 0.0) / FEED_FULL_MOVE_PCT, 1.0)
    age_days = max((now - card["first_seen"]).total_seconds() / 86400, 0.0)
    freshness = 0.5 ** (age_days / FEED_HALF_LIFE_DAYS)
    score = 35 * breadth + 15 * speed + 20 * move + 10 * (card["novelty"] or 0.0) + 20 * freshness
    if card["kind"] == "commentary":
        score *= FEED_COMMENTARY_WEIGHT
    return round(score, 1)


# --- model calls ----------------------------------------------------------------

MATCH_PROMPT = """You group financial-media coverage of {ticker} ({company}) into stories. A story is ONE
underlying development -- an earnings report, an executive change, a deal, a product launch,
a lawsuit or probe, a guidance change, an analyst action, a big price move and its stated
cause -- or one recurring line of commentary.

New mention ({when}, {channel}):
"{context}"

Open stories about {ticker} from the past week, newest activity first:
{candidates}

Return JSON: {{"match": <number of the story this mention is about, or null>, "headline": <string or null>, "kind": "event" or "commentary"}}

- match: the story's number ONLY if this mention is about the same underlying development.
  Mentioning the same company or the same broad theme does NOT make it the same story.
  "Shares fall 5% after report of the CEO's affair" and "CEO steps down amid scandal" ARE the
  same story. "Strong AI chip demand" and "Data center revenue beat estimates" are NOT, unless
  both clearly describe the same earnings report.
- headline: when match is null, at most 10 words naming the development this mention reports
  -- what happened, not how good the company is. Do not start with the company name. When
  match is a number, null.
- kind: "event" if the mention reports a discrete, datable development; "commentary" if it is
  opinion, outlook or analysis with no new fact."""

REVIEW_PROMPT = """These mentions of {ticker} ({company}) were grouped as one story, earliest first:
{lines}

Return JSON: {{"headline": <string>, "kind": "event" or "commentary"}}

- headline: at most 10 words naming the specific development they share -- what happened, with
  the key fact or number if one is stated. Do not start with the company name.
- kind: "event" if they report a discrete, datable development; "commentary" if they share only
  opinion, outlook or analysis with no new fact."""


async def _complete_json(prompt: str) -> Optional[str]:
    client = openai.AsyncOpenAI(api_key=settings.openai_api_key)
    response = await _create_with_retry(
        client,
        model=STORY_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0,
        max_tokens=120,
    )
    return response.choices[0].message.content


async def _ask_model(
    ticker: str, company: Optional[str], mention: StockMention, channel: str, candidates: list[Story]
) -> Optional[dict]:
    listed = "\n".join(f"{i}. {s.headline}" for i, s in enumerate(candidates, 1)) or "(none)"
    prompt = MATCH_PROMPT.format(
        ticker=ticker,
        company=company or ticker,
        when=mention.mentioned_at.strftime("%b %-d, %Y"),
        channel=channel,
        context=(mention.context or "").strip()[:600],
        candidates=listed,
    )
    try:
        return parse_story_verdict(await _complete_json(prompt), len(candidates))
    except Exception:
        logger.exception("Story match call failed for %s; starting a new story", ticker)
        return None


async def review_story(db: AsyncSession, story: Story) -> None:
    """Rewrite a story's headline and kind from several of its members. The first
    headline came from one mention, which is often the vaguest ("a controversial
    claim involving the CEO"); by the time a story spreads there's enough to name it."""
    story.reviewed_at = datetime.utcnow()
    if not settings.has_openai:
        return
    stock = await db.get(Stock, story.stock_id)
    rows = (
        await db.execute(
            select(StockMention.context, Source.channel, Source.type)
            .join(Source, StockMention.source_id == Source.id)
            .where(StockMention.story_id == story.id, StockMention.context.isnot(None), scored_source_filter())
            .order_by(StockMention.mentioned_at)
            .limit(8)
        )
    ).all()
    if not rows:
        return
    lines = "\n".join(f"- ({channel_key(ch, t)}) {ctx.strip()[:400]}" for ctx, ch, t in rows)
    prompt = REVIEW_PROMPT.format(ticker=stock.ticker, company=stock.company_name or stock.ticker, lines=lines)
    try:
        verdict = parse_story_verdict(await _complete_json(prompt), 0)
    except Exception:
        logger.exception("Story review call failed for story %s", story.id)
        return
    if verdict:
        story.headline = verdict["headline"] or story.headline
        story.kind = verdict["kind"] or story.kind


# --- assignment -----------------------------------------------------------------


async def _open_stories(db: AsyncSession, stock_id, at: datetime) -> list[Story]:
    """The stock's stories with a mention within STORY_GAP_DAYS either side of `at`,
    newest activity first. Either side, because backfills and late-processed
    sources arrive out of order."""
    gap = timedelta(days=STORY_GAP_DAYS)
    span = (
        select(
            StockMention.story_id.label("sid"),
            func.min(StockMention.mentioned_at).label("first_seen"),
            func.max(StockMention.mentioned_at).label("last_seen"),
        )
        .where(StockMention.stock_id == stock_id, StockMention.story_id.isnot(None))
        .group_by(StockMention.story_id)
        .subquery()
    )
    return list(
        (
            await db.execute(
                select(Story)
                .join(span, Story.id == span.c.sid)
                .where(span.c.last_seen >= at - gap, span.c.first_seen <= at + gap)
                .order_by(desc(span.c.last_seen))
                .limit(MAX_CANDIDATES)
            )
        ).scalars().all()
    )


async def _assign_one(
    db: AsyncSession, mention: StockMention, channel: str, ticker: str, company: Optional[str], use_model: bool
) -> Story:
    candidates = await _open_stories(db, mention.stock_id, mention.mentioned_at)
    idx = best_match(mention.embedding, [s.centroid for s in candidates])
    target = candidates[idx] if idx is not None else None

    headline, kind = None, None
    if target is None and use_model:
        verdict = await _ask_model(ticker, company, mention, channel, candidates)
        if verdict is not None:
            if verdict["match"] is not None:
                target = candidates[verdict["match"]]
            else:
                headline, kind = verdict["headline"], verdict["kind"]

    if target is not None:
        target.centroid = update_centroid(target.centroid, target.centroid_n, mention.embedding)
        target.centroid_n += 1
        mention.story_id = target.id
        await db.flush()
        return target

    story = Story(
        stock_id=mention.stock_id,
        headline=headline or fallback_headline(mention.context),
        kind=kind,
        centroid=[float(x) for x in mention.embedding],
        centroid_n=1,
        created_at=datetime.utcnow(),
    )
    db.add(story)
    await db.flush()
    mention.story_id = story.id
    await db.flush()
    return story


async def assign_mentions(db: AsyncSession, mention_ids: list, use_model: bool = True) -> set:
    """Put each of these mentions (those embedded and not yet in a story) into a
    story, oldest first. Returns the ids of every story that gained a member."""
    if not mention_ids:
        return set()
    rows = (
        await db.execute(
            select(StockMention, Source.channel, Source.type, Stock.ticker, Stock.company_name)
            .join(Source, StockMention.source_id == Source.id)
            .join(Stock, StockMention.stock_id == Stock.id)
            .where(
                StockMention.id.in_(mention_ids),
                StockMention.embedding.isnot(None),
                StockMention.story_id.is_(None),
                scored_source_filter(),
            )
            .order_by(StockMention.mentioned_at)
        )
    ).all()
    touched = set()
    model = use_model and settings.has_openai
    for mention, ch, stype, ticker, company in rows:
        story = await _assign_one(db, mention, channel_key(ch, stype), ticker, company, model)
        touched.add(story.id)
    await db.commit()
    return touched


# --- reading --------------------------------------------------------------------


async def load_story_cards(db: AsyncSession, story_ids: list, member_limit: Optional[int] = 6) -> dict:
    """Everything the UI shows about each story, keyed by id: who broke it, how it
    spread, its sentiment, the price reaction, and its earliest members (all of
    them when `member_limit` is None)."""
    if not story_ids:
        return {}
    stories = (
        await db.execute(
            select(Story, Stock.ticker, Stock.company_name, Stock.symbol_status)
            .join(Stock, Story.stock_id == Stock.id)
            .where(Story.id.in_(story_ids))
        )
    ).all()
    member_rows = (
        await db.execute(
            select(
                StockMention.story_id,
                StockMention.mentioned_at,
                StockMention.sentiment_score,
                StockMention.context,
                Source.id,
                Source.title,
                Source.channel,
                Source.type,
                Source.url,
                StockMention.novelty,
            )
            .join(Source, StockMention.source_id == Source.id)
            .where(StockMention.story_id.in_(story_ids), scored_source_filter())
            .order_by(StockMention.mentioned_at)
            # Appended, and read by name, so the positional reads below don't shift.
            .add_columns(
                StockMention.speaker_name,
                StockMention.speaker_role,
                StockMention.speaker_company,
                StockMention.is_executive_remark,
            )
        )
    ).all()
    members: dict = {}
    for row in member_rows:
        members.setdefault(row[0], []).append(row)

    bench_id = (await db.execute(select(Stock.id).where(Stock.ticker == BENCHMARK_TICKER))).scalar_one_or_none()
    stock_ids = list({s.stock_id for s, *_ in stories})
    # Nothing before the oldest story's base close is needed.
    price_start = member_rows[0][1].date() - timedelta(days=MAX_BASE_GAP_DAYS) if member_rows else None
    prices = await load_price_series(db, stock_ids + ([bench_id] if bench_id else []), since=price_start)
    bench = prices.get(bench_id) if bench_id else None

    cards = {}
    for story, ticker, company, symbol_status in stories:
        rows = members.get(story.id)
        if not rows:
            continue  # every member was reprocessed away; nothing left to show
        spread = spread_metrics([(r[1], channel_key(r[6], r[7])) for r in rows])
        sentiments = [r[2] for r in rows if r[2] is not None]
        first = rows[0]
        cards[story.id] = {
            "id": str(story.id),
            "ticker": ticker,
            "company_name": company,
            "headline": story.headline,
            "kind": story.kind,
            "first_seen": spread["first_seen"],
            "last_seen": spread["last_seen"],
            "mention_count": len(rows),
            "source_count": len({r[4] for r in rows}),
            "channel_count": spread["channel_count"],
            "channels": spread["channels"][:8],
            "spread_at": spread["crossed_at"],
            "hours_to_spread": spread["hours_to_spread"],
            "spread_hours": spread["spread_hours"],
            "mentions_24h": spread["mentions_24h"],
            # The most novel member, not the mean: once a story spreads, every later
            # mention echoes the first by definition.
            "novelty": max((r[9] for r in rows if r[9] is not None), default=None),
            "avg_sentiment": round(sum(sentiments) / len(sentiments), 1) if sentiments else 0.0,
            "first_source": {
                "title": first[5],
                "channel": channel_key(first[6], first[7]),
                "type": first[7],
                "url": first[8],
            },
            "price": price_reaction(prices.get(story.stock_id), bench, spread["first_seen"].date())
            if symbol_status in (None, "ok")
            else None,
            "members": [
                {
                    "mentioned_at": r[1],
                    "sentiment": r[2],
                    "context": r[3],
                    "title": r[5],
                    "channel": channel_key(r[6], r[7]),
                    "type": r[7],
                    "url": r[8],
                    "speaker": speaker_payload(r),
                }
                for r in rows[:member_limit]
            ],
        }
    return cards


async def get_stock_stories(db: AsyncSession, stock_id, days: int = 30, limit: int = 20) -> dict:
    """The stock's stories with coverage in the window, most covered first, and how
    much of the window's coverage was repetition of a story already running."""
    since = datetime.utcnow() - timedelta(days=days)
    in_window = (StockMention.stock_id == stock_id, StockMention.mentioned_at >= since)

    mention_count, assigned = (
        await db.execute(
            select(func.count(StockMention.id), func.count(StockMention.story_id))
            .join(Source, StockMention.source_id == Source.id)
            .where(*in_window, scored_source_filter())
        )
    ).one()
    ranked = (
        await db.execute(
            select(StockMention.story_id, func.count(StockMention.id).label("n"), func.max(StockMention.mentioned_at).label("last"))
            .join(Source, StockMention.source_id == Source.id)
            .where(*in_window, StockMention.story_id.isnot(None), scored_source_filter())
            .group_by(StockMention.story_id)
            .order_by(desc("n"), desc("last"))
        )
    ).all()
    story_count = len(ranked)
    top = [sid for sid, _, _ in ranked[:limit]]
    cards = await load_story_cards(db, top)
    novelty = (
        await db.execute(select(StockMomentum.novelty_7d).where(StockMomentum.stock_id == stock_id))
    ).scalar_one_or_none()

    return {
        "window_days": days,
        "mention_count": mention_count,
        "assigned_count": assigned,
        "story_count": story_count,
        "echo_ratio": round(1 - story_count / assigned, 3) if assigned else None,
        "novelty_7d": novelty,
        "stories": [cards[sid] for sid in top if sid in cards],
    }


async def get_story_feed(db: AsyncSession, days: int = 3, limit: int = 20, now: Optional[datetime] = None) -> dict:
    """The stories that matter most across every stock, of those with coverage in
    the window. Figures describe the whole story, not just its part in the window."""
    now = now or datetime.utcnow()
    # The SQL twin of channel_key.
    outlet = func.coalesce(func.nullif(func.trim(Source.channel), ""), Source.type, "unknown")
    pool = (
        await db.execute(
            select(StockMention.story_id, func.count(func.distinct(outlet)).label("channels"))
            .join(Source, StockMention.source_id == Source.id)
            .where(
                StockMention.mentioned_at >= now - timedelta(days=days),
                StockMention.story_id.isnot(None),
                scored_source_filter(),
            )
            .group_by(StockMention.story_id)
            .order_by(desc("channels"), desc(func.max(StockMention.mentioned_at)))
            .limit(max(FEED_POOL, limit))
        )
    ).all()
    cards = await load_story_cards(db, [sid for sid, _ in pool], member_limit=None)

    stories = []
    for sid, window_channels in pool:
        card = cards.get(sid)
        if card is None:
            continue
        members = card.pop("members")
        stories.append(
            {
                **card,
                "importance": importance(card, window_channels, now),
                "takeaways": pick_takeaways(card["headline"], members),
                "sources": list_sources(members),
            }
        )
    stories.sort(key=lambda s: (s["importance"], s["last_seen"]), reverse=True)
    return {"window_days": days, "stories": stories[:limit]}
