"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Star, Loader2, AlertCircle, Undo2 } from "lucide-react";
import type { WatchlistItem, WatchlistRange } from "@/types";
import { getWatchlist, addToWatchlist, removeFromWatchlist } from "@/lib/api";
import { WatchlistRow, WATCH_ROW_GRID, WATCH_COL1_GRID } from "@/components/watchlist/WatchlistRow";
import { AddTickerField } from "@/components/watchlist/AddTickerField";

type SortKey =
  | "ticker"
  | "momentum_score"
  | "mentions"
  | "mover"
  | "current_price"
  | "market_cap"
  | "rsi_14"
  | "added_at";

const STRING_KEYS: SortKey[] = ["ticker"];

const RANGES: { key: WatchlistRange; label: string }[] = [
  { key: "7d", label: "7D" },
  { key: "30d", label: "30D" },
  { key: "all", label: "ALL" },
];

/** Total mentions across all three baskets in the current window. */
function totalMentions(item: WatchlistItem): number {
  return Object.values(item.baskets).reduce((sum, b) => sum + b.mention_count, 0);
}

/** Net change across all three baskets -- what "biggest mover" sorts on. */
function totalDelta(item: WatchlistItem): number {
  return Object.values(item.baskets).reduce((sum, b) => sum + b.mention_delta, 0);
}

export default function WatchlistPage() {
  const router = useRouter();
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [range, setRange] = useState<WatchlistRange>("7d");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [sortKey, setSortKey] = useState<SortKey>("added_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [selected, setSelected] = useState<string | null>(null);
  // A duplicate add points at the row that already exists instead of showing an
  // error -- the ticker being present is what the user wanted, not a failure.
  const [flashed, setFlashed] = useState<string | null>(null);
  // Removal is undoable rather than confirmed: a modal on every delete costs more
  // than it saves when the action is this cheap to reverse.
  const [undo, setUndo] = useState<WatchlistItem | null>(null);
  const undoTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const load = useCallback(
    (r: WatchlistRange) => {
      setLoading(true);
      setError(null);
      getWatchlist(r)
        .then((res) => setItems(res.items))
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    },
    []
  );

  useEffect(() => {
    load(range);
  }, [range, load]);

  useEffect(() => () => {
    if (undoTimer.current) clearTimeout(undoTimer.current);
  }, []);

  function flash(ticker: string) {
    setFlashed(ticker);
    setTimeout(() => setFlashed((t) => (t === ticker ? null : t)), 2000);
    listRef.current
      ?.querySelector(`[data-row-ticker="${ticker}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function handleAdd(ticker: string) {
    setAddError(null);

    const existing = items.find((i) => i.ticker === ticker);
    if (existing) {
      flash(ticker);
      return;
    }

    setAdding(true);
    try {
      const item = await addToWatchlist(ticker, range);
      setItems((prev) => [item, ...prev.filter((i) => i.ticker !== item.ticker)]);
      flash(item.ticker);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      // The server is the real authority on duplicates -- another tab may have
      // added it since this list loaded.
      if (/already on the watchlist/i.test(message)) {
        flash(ticker);
        load(range);
      } else {
        setAddError(message);
      }
    } finally {
      setAdding(false);
    }
  }

  function handleRemove(item: WatchlistItem) {
    setItems((prev) => prev.filter((i) => i.ticker !== item.ticker));
    setUndo(item);
    if (undoTimer.current) clearTimeout(undoTimer.current);
    undoTimer.current = setTimeout(() => setUndo(null), 8000);

    removeFromWatchlist(item.ticker).catch(() => {
      // Put it back and drop the undo offer -- the row never actually left.
      setUndo(null);
      load(range);
    });
  }

  async function handleUndo() {
    const item = undo;
    if (!item) return;
    setUndo(null);
    if (undoTimer.current) clearTimeout(undoTimer.current);
    try {
      const restored = await addToWatchlist(item.ticker, range);
      setItems((prev) => [restored, ...prev.filter((i) => i.ticker !== restored.ticker)]);
      flash(restored.ticker);
    } catch {
      load(range);
    }
  }

  function handleSort(key: SortKey) {
    if (key === sortKey) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(STRING_KEYS.includes(key) ? "asc" : "desc");
    }
  }

  const visible = useMemo(() => {
    const dir = sortDir === "desc" ? -1 : 1;
    const value = (i: WatchlistItem): string | number | null => {
      switch (sortKey) {
        case "mentions":
          return totalMentions(i);
        case "mover":
          return totalDelta(i);
        case "added_at":
          return new Date(i.added_at).getTime();
        case "ticker":
          return i.ticker;
        default:
          return i[sortKey] ?? null;
      }
    };

    return [...items].sort((a, b) => {
      const av = value(a);
      const bv = value(b);
      // Missing sinks to the bottom in both directions -- unknown is not "large".
      const aMissing = av == null;
      const bMissing = bv == null;
      if (aMissing || bMissing) return aMissing && bMissing ? 0 : aMissing ? 1 : -1;
      if (typeof av === "string" || typeof bv === "string") {
        return String(av).localeCompare(String(bv)) * dir;
      }
      return ((av as number) - (bv as number)) * dir;
    });
  }, [items, sortKey, sortDir]);

  useEffect(() => {
    if (visible.length === 0) {
      setSelected(null);
    } else if (!selected || !visible.some((i) => i.ticker === selected)) {
      setSelected(visible[0].ticker);
    }
  }, [visible, selected]);

  /** ↑/↓ move the selection, Enter opens the ticker. Ignored while typing so the
   *  add field keeps its own arrow-key behaviour. */
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const el = document.activeElement as HTMLElement | null;
      const tag = el?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el?.isContentEditable) return;
      if (visible.length === 0) return;

      const i = visible.findIndex((s) => s.ticker === selected);
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSelected(visible[Math.min(i + 1, visible.length - 1)].ticker);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setSelected(visible[Math.max(i - 1, 0)].ticker);
      } else if (e.key === "Enter" && selected) {
        e.preventDefault();
        router.push(`/stocks/${selected}`);
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [visible, selected, router]);

  const moved = useMemo(
    () => items.filter((i) => i.previous_stage && i.stage && i.previous_stage !== i.stage).length,
    [items]
  );

  const header = (label: string, key: SortKey, align: "left" | "right" = "left") => {
    const active = sortKey === key;
    return (
      <button
        type="button"
        onClick={() => handleSort(key)}
        className={`font-mono text-[11px] font-medium tracking-[0.06em] transition-colors ${
          align === "right" ? "text-right" : "text-left"
        } ${active ? "text-[#e8e6e3]" : "text-[#6f6f75] hover:text-[#a9a7a3]"}`}
      >
        {label}
        <span aria-hidden="true" className={active ? "ml-1" : "ml-1 opacity-0"}>
          {sortDir === "asc" ? "▴" : "▾"}
        </span>
      </button>
    );
  };

  return (
    <div>
      <div className="flex items-end justify-between gap-4 flex-wrap px-[22px] pb-3 pt-1">
        <div>
          <h1 className="flex items-center gap-2 text-[18px] font-semibold leading-tight">
            <Star className="h-4 w-4 text-[#e8b04a]" />
            Watchlist
          </h1>
          <p className="font-mono text-[12px] text-[#6f6f75]">
            {items.length} tracked · {moved} changed stage this week
            {range !== "all" && " · counts vs prior window"}
          </p>
        </div>

        <div className="flex items-center gap-3">
          <AddTickerField onAdd={handleAdd} adding={adding} />
          {/* Range toggle: the windowed views are what make this page answer
              "what changed", ALL restores lifetime totals. */}
          <div className="flex items-center gap-0.5 rounded-sm border border-[#26262a] p-0.5">
            {RANGES.map(({ key, label }) => (
              <button
                key={key}
                type="button"
                onClick={() => setRange(key)}
                aria-pressed={range === key}
                className={`rounded-[2px] px-2 py-1 font-mono text-[11px] transition-colors ${
                  range === key
                    ? "bg-[#26262a] text-[#e8e6e3]"
                    : "text-[#6f6f75] hover:text-[#a9a7a3]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {addError && (
        <div className="mx-[22px] mb-2 flex items-center gap-2 text-[12px] text-down">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          {addError}
        </div>
      )}

      {/* Sticky column header, on the same grid as the rows. */}
      <div
        className="dock-thead-1b grid items-center gap-4 border-b border-[#1c1c1f] bg-background px-[22px] py-[10px]"
        style={{ gridTemplateColumns: WATCH_ROW_GRID }}
      >
        <div className="grid min-w-0 gap-[14px]" style={{ gridTemplateColumns: WATCH_COL1_GRID }}>
          {header("TICKER", "ticker")}
          {header("STAGE", "momentum_score")}
          {header("ADDED", "added_at")}
        </div>
        {/* Sits over the basket strip: "mentions" sorts on the totals shown,
            "mover" on their net change. */}
        <div className="flex items-center gap-2">
          {header("MENTIONS", "mentions")}
          <span className="text-[#3f3f45]">/</span>
          {header("MOVER", "mover")}
        </div>
        <div className="text-right">{header("PRICE", "current_price", "right")}</div>
        <div className="text-right">{header("MKT CAP", "market_cap", "right")}</div>
        <div className="text-right">{header("RSI", "rsi_14", "right")}</div>
        <div />
      </div>

      {loading ? (
        <div className="flex h-32 items-center justify-center">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <p className="px-[22px] py-4 text-sm text-down">Error: {error}</p>
      ) : items.length === 0 ? (
        <div className="py-12 text-center text-muted-foreground">
          <Star className="mx-auto mb-3 h-8 w-8 opacity-25" />
          <p className="text-sm">
            Nothing on your watchlist yet. Add a ticker above to start tracking it.
          </p>
          <p className="mt-1 text-sm">
            <Link href="/onboarding" className="text-primary underline-offset-4 hover:underline">
              Or pick sectors in Quick Setup
            </Link>
          </p>
        </div>
      ) : (
        <div ref={listRef} role="rowgroup">
          {visible.map((item) => (
            <div key={item.ticker} data-row-ticker={item.ticker}>
              <WatchlistRow
                item={item}
                range={range}
                selected={item.ticker === selected}
                highlighted={item.ticker === flashed}
                onSelect={() => setSelected(item.ticker)}
                onRemove={() => handleRemove(item)}
              />
            </div>
          ))}
        </div>
      )}

      {undo && (
        <div
          role="status"
          className="fixed bottom-6 left-1/2 z-50 flex -translate-x-1/2 items-center gap-3 rounded-sm border border-[#26262a] bg-[#101013] px-3 py-2 shadow-lg"
        >
          <span className="font-mono text-[12px] text-[#a9a7a3]">
            Removed {undo.ticker}
          </span>
          <button
            type="button"
            onClick={handleUndo}
            className="flex items-center gap-1 rounded-sm px-2 py-1 font-mono text-[11px] text-[#e8e6e3] transition-colors hover:bg-[#1c1c20]"
          >
            <Undo2 className="h-3 w-3" />
            UNDO
          </button>
        </div>
      )}
    </div>
  );
}
