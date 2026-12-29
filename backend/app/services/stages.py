"""Narrative stage and tone: two separate readings of how a stock or theme is covered.

Stage describes the *amount* of coverage -- whether a story is arriving, picking up,
saturated, cooling off or absent. Tone describes what the coverage *says*. They used to
be one label derived only from average sentiment, so "Building" never meant building.

Everything here is computed as of a moment from mentions published by then, so the live
app and the backtest classify with the same code."""
import bisect
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Source, StockMention
from app.services.momentum import PRIOR_WINDOW_DAYS, RECENT_WINDOW_DAYS, counted_mention_filter
from app.services.signals import crowding_signal

# Life-cycle order. This is a sequence, not a ranking from bad to good.
STAGES = ("emerging", "building", "crowded", "steady", "fading", "quiet")
TONES = ("positive", "mixed", "negative")

WINDOW_DAYS = RECENT_WINDOW_DAYS + PRIOR_WINDOW_DAYS
# Below this many mentions, or sources, in the window there is no trend or tone to read.
MIN_MENTIONS = 3
MIN_SOURCES = 2
# Last week's mentions against the expected pace, after shrinking both by PACE_PSEUDO so
# that one mention where none was expected isn't a surge.
PACE_PSEUDO = 2.0
BUILDING_PACE = 1.25
FADING_PACE = 0.8
TONE_THRESHOLD = 20.0
# "Previous stage" is the reading this long ago.
COMPARE_DAYS = 7
# A new stage has to hold for two daily readings in a row before it is adopted, so one
# mention crossing a threshold doesn't flip the label for a day. How far back to look
# for the last stage that did hold.
CONFIRM_LOOKBACK_DAYS = 14


@dataclass(frozen=True)
class Coverage:
    """One stock's or theme's mentions in the trailing 30 days, as of a moment."""
    recent: int                 # last 7 days
    prior: int                  # the 23 days before that
    sources: int                # distinct sources in the window
    sentiment: float            # mean over the window
    is_new: bool                # first ever mention falls inside the window
    novelty: Optional[float]    # mean over the last 7 days

    @property
    def total(self) -> int:
        return self.recent + self.prior


@dataclass(frozen=True)
class Reading:
    stage: str
    tone: Optional[str]         # None when there is too little coverage to say


def pace(recent: int, prior: int, volume_ratio: float) -> float:
    """Last week's mentions relative to what the prior 23 days predict. `volume_ratio`
    is the same week-over-prior ratio for all mentions together, so a holiday week or a
    paused feed, which thins out everyone's coverage, doesn't read as fading."""
    return (recent + PACE_PSEUDO) / (prior * volume_ratio + PACE_PSEUDO)


def classify_tone(c: Coverage) -> Optional[str]:
    if c.total < MIN_MENTIONS or c.sources < MIN_SOURCES:
        return None
    if c.sentiment >= TONE_THRESHOLD:
        return "positive"
    return "negative" if c.sentiment <= -TONE_THRESHOLD else "mixed"


def classify_stage(c: Coverage, volume_ratio: float, crowded: bool = False) -> str:
    if crowded:
        return "crowded"
    if c.is_new and c.sources >= MIN_SOURCES:
        return "emerging"
    if c.total < MIN_MENTIONS:
        return "quiet"
    p = pace(c.recent, c.prior, volume_ratio)
    if p >= BUILDING_PACE:
        return "building"
    return "fading" if p <= FADING_PACE else "steady"


def _day_end(day: date) -> datetime:
    return datetime.combine(day, time.max)


class CoverageHistory:
    """Every scored mention, indexed so any stock can be read as of any moment."""

    def __init__(self, mentions):
        """`mentions`: (parent_id, mentioned_at, sentiment, source_id, novelty)."""
        grouped: dict = defaultdict(list)
        for parent_id, *rest in mentions:
            grouped[parent_id].append(rest)
        self._rows = {pid: sorted(rows, key=lambda r: r[0]) for pid, rows in grouped.items()}
        self._times = {pid: [r[0] for r in rows] for pid, rows in self._rows.items()}
        self._all_times = sorted(t for times in self._times.values() for t in times)

    @property
    def parent_ids(self) -> list:
        return list(self._rows)

    @staticmethod
    def _cuts(times: list, at: datetime) -> tuple[int, int, int]:
        end = bisect.bisect_right(times, at)
        return (
            bisect.bisect_left(times, at - timedelta(days=WINDOW_DAYS), 0, end),
            bisect.bisect_left(times, at - timedelta(days=RECENT_WINDOW_DAYS), 0, end),
            end,
        )

    def window_total(self, at: datetime) -> int:
        lo, _, end = self._cuts(self._all_times, at)
        return end - lo

    def volume_ratio(self, at: datetime) -> float:
        lo, mid, end = self._cuts(self._all_times, at)
        return (end - mid) / (mid - lo) if mid > lo else RECENT_WINDOW_DAYS / PRIOR_WINDOW_DAYS

    def coverage(self, parent_id, at: datetime) -> Coverage:
        times = self._times.get(parent_id, [])
        lo, mid, end = self._cuts(times, at)
        rows = self._rows.get(parent_id, [])[lo:end]
        novelty = [r[3] for r in rows[mid - lo:] if r[3] is not None]
        return Coverage(
            recent=end - mid,
            prior=mid - lo,
            sources=len({r[2] for r in rows}),
            sentiment=statistics.fmean(float(r[1] or 0) for r in rows) if rows else 0.0,
            is_new=lo == 0 and end > 0,
            novelty=statistics.fmean(novelty) if novelty else None,
        )

    def _attention_percentile(self, recent: int, at: datetime) -> float:
        """Mid-rank of a 7-day mention count among everything mentioned that week."""
        counts = [end - mid for _, mid, end in (self._cuts(t, at) for t in self._times.values()) if end > mid]
        below = sum(c < recent for c in counts)
        ties = sum(c == recent for c in counts)
        return (below + 0.5 * ties) / len(counts) if counts else 0.0

    def _raw_stage(self, parent_id, at: datetime) -> str:
        c = self.coverage(parent_id, at)
        # The percentile scans every stock, so first ask whether it could matter.
        crowded = (
            crowding_signal(1.0, c.sentiment, c.novelty, c.recent) is not None
            and crowding_signal(self._attention_percentile(c.recent, at), c.sentiment, c.novelty, c.recent) is not None
        )
        return classify_stage(c, self.volume_ratio(at), crowded)

    def stage(self, parent_id, at: datetime) -> str:
        """The latest stage that held for two daily readings in a row: `at` itself, then
        the end of each day before it. Uses nothing published after `at`."""
        newest = current = self._raw_stage(parent_id, at)
        for back in range(1, CONFIRM_LOOKBACK_DAYS + 1):
            day_before = self._raw_stage(parent_id, _day_end(at.date() - timedelta(days=back)))
            if day_before == current:
                return current
            current = day_before
        return newest

    def read(self, parent_id, at: datetime) -> Reading:
        return Reading(self.stage(parent_id, at), classify_tone(self.coverage(parent_id, at)))

    def transitions(self, parent_id, until: datetime, days: int = 120) -> list[dict]:
        """The days a stock entered each stage over the last `days`, newest first."""
        out: list[dict] = []
        previous = None
        for back in range(days, -1, -1):
            day = until.date() - timedelta(days=back)
            stage = self.stage(parent_id, _day_end(day) if back else until)
            if stage != previous and (previous is not None or stage != "quiet"):
                out.append({"date": day.isoformat(), "stage": stage})
            previous = stage
        return out[::-1]


async def load_coverage_history(db: AsyncSession, mention_model=StockMention) -> CoverageHistory:
    parent_col = mention_model.stock_id if mention_model is StockMention else mention_model.theme_id
    novelty = mention_model.novelty if hasattr(mention_model, "novelty") else None
    cols = [parent_col, mention_model.mentioned_at, mention_model.sentiment_score, mention_model.source_id]
    rows = (
        await db.execute(
            select(*cols, *([novelty] if novelty is not None else []))
            .join(Source, mention_model.source_id == Source.id)
            .where(mention_model.mentioned_at.isnot(None), counted_mention_filter(mention_model))
        )
    ).all()
    return CoverageHistory(tuple(r) if novelty is not None else (*r, None) for r in rows)


async def load_stage_fields(db: AsyncSession, parent_ids: list, mention_model=StockMention) -> dict:
    """{id: {stage, previous_stage, tone}} for a page of stocks or themes, in one query."""
    if not parent_ids:
        return {}
    history = await load_coverage_history(db, mention_model)
    now = datetime.utcnow()
    then = now - timedelta(days=COMPARE_DAYS)
    out = {}
    for pid in parent_ids:
        reading = history.read(pid, now)
        out[pid] = {
            "stage": reading.stage, "tone": reading.tone, "previous_stage": history.read(pid, then).stage,
        }
    return out


# --- backtest ---------------------------------------------------------------------

# Days before the corpus had this many mentions in its window are skipped: with a
# handful of sources, every stock looks new.
MIN_WINDOW_MENTIONS = 100


@dataclass(frozen=True)
class StageObservation:
    parent_id: object
    day: int                    # index into the benchmark's trading days
    stage: str
    tone: Optional[str]
    entered: bool               # first trading day in this stage
    excess: float


def summarize_group(group: list[StageObservation], day_mean: dict, horizon: int) -> dict:
    """Outcome of one group. The t-stat compares the group with every covered stock on
    the same days, averaged over non-overlapping `horizon`-day blocks: neighbouring
    days share most of their return window, so counting them separately would make
    noise look like proof."""
    excess = [o.excess for o in group]
    by_day: dict = defaultdict(list)
    for o in group:
        if o.day in day_mean:
            by_day[o.day].append(o.excess)
    blocks: dict = defaultdict(list)
    for day, values in by_day.items():
        blocks[day // horizon].append(statistics.fmean(values) - day_mean[day])
    edges = [statistics.fmean(v) for v in blocks.values()]
    t = None
    if len(edges) >= 3 and statistics.stdev(edges) > 0:
        t = round(statistics.fmean(edges) / (statistics.stdev(edges) / len(edges) ** 0.5), 2)
    entries = [o.excess for o in group if o.entered]
    pct = lambda x: round(x * 100, 2)
    return {
        "n": len(group),
        "stocks": len({o.parent_id for o in group}),
        "mean_excess_pct": pct(statistics.fmean(excess)),
        "median_excess_pct": pct(statistics.median(excess)),
        "hit_rate": round(sum(e > 0 for e in excess) / len(excess), 3),
        "edge_pct": pct(statistics.fmean(edges)) if edges else None,
        "t_stat": t,
        "blocks": len(edges),
        "entries": len(entries),
        "entry_median_excess_pct": pct(statistics.median(entries)) if entries else None,
        "entry_hit_rate": round(sum(e > 0 for e in entries) / len(entries), 3) if entries else None,
    }


def summarize_stages(obs: list[StageObservation], horizon: int) -> dict:
    by_day: dict = defaultdict(list)
    for o in obs:
        if o.stage != "quiet":
            by_day[o.day].append(o.excess)
    day_mean = {d: statistics.fmean(v) for d, v in by_day.items()}

    def table(key, names):
        groups: dict = defaultdict(list)
        for o in obs:
            groups[key(o)].append(o)
        return [{"name": n, **summarize_group(groups[n], day_mean, horizon)} for n in names if groups[n]]

    covered = [o for o in obs if o.stage != "quiet"]
    return {
        "stages": table(lambda o: o.stage, STAGES),
        "tones": table(lambda o: o.tone, TONES),
        "combined": table(
            lambda o: f"{o.stage}/{o.tone}", [f"{s}/{t}" for s in STAGES if s != "quiet" for t in TONES]
        ),
        "all_covered": summarize_group(covered, day_mean, horizon) if covered else None,
    }


async def run_stage_backtest(db: AsyncSession, horizon: int = 20) -> dict:
    """What stocks did against SPY after each stage and tone. A day is read at its end
    and the position opens at the *next* close, so nothing published after a close is
    credited with that day's move."""
    from app.models.models import Stock
    from app.services.research import BENCHMARK_TICKER, load_price_series

    history = await load_coverage_history(db)
    bench_id = (await db.execute(select(Stock.id).where(Stock.ticker == BENCHMARK_TICKER))).scalar_one_or_none()
    prices = await load_price_series(db, history.parent_ids + ([bench_id] if bench_id else []))
    bench = prices.get(bench_id)
    empty = {"horizon": horizon, "date_from": None, "date_to": None, "n_days": 0,
             "stages": [], "tones": [], "combined": [], "all_covered": None}
    if bench is None:
        return empty

    days: list[tuple[int, date]] = [
        (i, d) for i, d in enumerate(bench.dates)
        if i + 1 + horizon < len(bench.dates)
        and history.window_total(_day_end(d)) >= MIN_WINDOW_MENTIONS
    ]
    index = {pid: {d: i for i, d in enumerate(prices[pid].dates)} for pid in history.parent_ids if pid in prices}
    previous: dict = {}
    obs: list[StageObservation] = []
    for i, d in days:
        at = _day_end(d)
        opens, closes = bench.dates[i + 1], bench.dates[i + 1 + horizon]
        market = bench.closes[i + 1 + horizon] / bench.closes[i + 1] - 1
        for pid, where in index.items():
            if pid == bench_id:
                continue
            c = history.coverage(pid, at)
            if c.total == 0 and pid not in previous:
                continue        # never covered yet
            r = history.read(pid, at)
            entered = pid in previous and previous[pid] != r.stage
            previous[pid] = r.stage
            a, b = where.get(opens), where.get(closes)
            if a is None or b is None or prices[pid].closes[a] <= 0:
                continue
            obs.append(StageObservation(
                pid, i, r.stage, r.tone, entered, prices[pid].closes[b] / prices[pid].closes[a] - 1 - market,
            ))
    if not obs:
        return empty
    return {
        "horizon": horizon, "date_from": days[0][1].isoformat(), "date_to": days[-1][1].isoformat(),
        "n_days": len(days), **summarize_stages(obs, horizon),
    }
