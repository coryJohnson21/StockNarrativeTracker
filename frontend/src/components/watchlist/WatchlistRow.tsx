"use client";

import Link from "next/link";
import { X, Youtube, Newspaper, MessagesSquare, Landmark, AlertTriangle } from "lucide-react";
import type { WatchlistItem, BasketBreakdown, WatchlistRange } from "@/types";
import { stageColor, stageLabel, stageDirection, isStage } from "@/lib/stages";
import { formatPrice, formatLargeNumber } from "@/lib/utils";

/** The grid the rows and the sticky header both use -- declared once and imported
 *  by the header so the two can never drift apart, same contract as the /stocks
 *  list. Baskets get one shared column so they read as a single strip per row
 *  rather than four floating tiles. */
export const WATCH_ROW_GRID = "minmax(0,1fr) 360px 96px 70px 64px 32px";
export const WATCH_COL1_GRID = "132px 112px minmax(0,1fr)";

const BASKETS: { key: keyof WatchlistItem["baskets"]; label: string; icon: typeof Youtube }[] = [
  { key: "youtube", label: "YouTube", icon: Youtube },
  { key: "news", label: "News", icon: Newspaper },
  { key: "reddit", label: "Reddit", icon: MessagesSquare },
  { key: "filing", label: "Filings", icon: Landmark },
];

/** One basket's count plus its change against the preceding window of equal
 *  length. The delta is the point of the strip -- a bare total cannot tell you
 *  whether a story is building or already over. */
function Basket({
  label,
  icon: Icon,
  basket,
  showDelta,
}: {
  label: string;
  icon: typeof Youtube;
  basket: BasketBreakdown;
  showDelta: boolean;
}) {
  const empty = basket.mention_count === 0;
  const delta = basket.mention_delta;
  // A delta only means something once there is something to compare against:
  // 0 -> 0 is not news, and every basket starts there.
  const hasDelta = showDelta && delta !== 0;

  return (
    <div
      className="min-w-0"
      title={
        empty
          ? `${label}: no mentions in this window`
          : `${label}: ${basket.mention_count} mentions from ${basket.unique_sources} source${
              basket.unique_sources === 1 ? "" : "s"
            }${showDelta ? ` · ${delta >= 0 ? "+" : ""}${delta} vs prior window` : ""}`
      }
    >
      <div className="flex items-center gap-1 text-[10px] uppercase tracking-[0.06em] text-[#6f6f75]">
        <Icon className="h-3 w-3 shrink-0" />
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-0.5 flex items-baseline gap-1.5">
        <span
          className={`font-mono text-[13px] ${empty ? "text-[#4a4a4f]" : "text-foreground"}`}
        >
          {basket.mention_count}
        </span>
        {hasDelta && (
          <span
            className="font-mono text-[11px]"
            style={{ color: delta > 0 ? "var(--up-c)" : "var(--down-c)" }}
          >
            {delta > 0 ? "▲" : "▼"}
            {Math.abs(delta)}
          </span>
        )}
      </div>
      {/* Sentiment only where there is sentiment to report -- an empty basket gets
          a muted dash instead of a confident "0", which reads as neutral opinion
          rather than absence of data. */}
      {empty ? (
        <div className="font-mono text-[10px] text-[#3f3f45]">·</div>
      ) : (
        <div
          className="font-mono text-[10px]"
          style={{ color: basket.avg_sentiment >= 0 ? "var(--up-c)" : "var(--down-c)" }}
        >
          {basket.avg_sentiment >= 0 ? "+" : ""}
          {Math.round(basket.avg_sentiment)}
        </div>
      )}
    </div>
  );
}

export function WatchlistRow({
  item,
  range,
  selected,
  highlighted,
  onSelect,
  onRemove,
}: {
  item: WatchlistItem;
  range: WatchlistRange;
  selected: boolean;
  highlighted: boolean;
  onSelect: () => void;
  onRemove: () => void;
}) {
  const dir = stageDirection(item.previous_label, item.label);
  const rsi = item.rsi_14;
  const overbought = rsi != null && rsi >= 70;
  const oversold = rsi != null && rsi <= 30;
  const dead = item.symbol_status === "unknown" || item.symbol_status === "mismatch";
  const showDelta = range !== "all";

  return (
    <div
      role="row"
      tabIndex={-1}
      aria-selected={selected}
      onClick={onSelect}
      className={`grid items-start gap-4 px-[22px] py-[14px] cursor-pointer border-b border-[#161618] transition-colors ${
        selected ? "bg-[#16161a] shadow-[inset_3px_0_0_#e8e6e3]" : "hover:bg-[#141417]"
      } ${highlighted ? "ring-1 ring-inset ring-[#e8b04a]" : ""}`}
      style={{ gridTemplateColumns: WATCH_ROW_GRID }}
    >
      {/* Column 1: ticker, signal, company -- each in its own sub-column so they
          line up vertically down the page. */}
      <div
        className="grid min-w-0 gap-[14px] items-start"
        style={{ gridTemplateColumns: WATCH_COL1_GRID }}
      >
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <Link
              href={`/stocks/${item.ticker}`}
              onClick={(e) => e.stopPropagation()}
              className="font-mono text-[15px] font-semibold text-foreground hover:underline"
            >
              {item.ticker}
            </Link>
            {dead && (
              <span
                title={
                  item.symbol_status === "unknown"
                    ? "No such tradeable symbol -- a private company or a bad ticker"
                    : "Resolves to an index or ECN quote, not this company"
                }
              >
                <AlertTriangle className="h-3.5 w-3.5 text-[#e8b04a]" />
              </span>
            )}
          </div>
          <div className="truncate text-[12px] text-[#7c7c82]">
            {item.company_name ?? (
              <span className="text-[#5a5a60]">Not yet ingested</span>
            )}
          </div>
        </div>

        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="h-1.5 w-1.5 rounded-full shrink-0"
              style={{ background: stageColor(item.label) }}
            />
            <span className="text-[13px] font-medium" style={{ color: stageColor(item.label) }}>
              {isStage(item.label) ? stageLabel(item.label) : "—"}
            </span>
          </div>
          {/* Rendered only on a real change, so this sub-column can be scanned
              for the watched tickers that actually moved. */}
          {dir && (
            <div
              className="ml-[13px] mt-0.5 text-[11.5px]"
              style={{ color: dir === "up" ? "var(--up-c)" : "var(--down-c)" }}
            >
              {dir === "up" ? "↑" : "↓"} from {stageLabel(item.previous_label as never)}
            </div>
          )}
        </div>

        <div className="min-w-0">
          {item.momentum_score != null && (
            <div className="font-mono text-[12px] text-[#a9a7a3]">
              score {item.momentum_score.toFixed(1)}
            </div>
          )}
          {item.unique_sources != null && item.unique_sources > 0 && (
            <div className="font-mono text-[11px] text-[#6f6f75]">
              {item.unique_sources} src
            </div>
          )}
        </div>
      </div>

      {/* The four baskets as one aligned strip -- the reason this page exists. */}
      <div className="grid grid-cols-4 gap-2.5 min-w-0">
        {BASKETS.map(({ key, label, icon }) => (
          <Basket
            key={key}
            label={label}
            icon={icon}
            basket={item.baskets[key]}
            showDelta={showDelta}
          />
        ))}
      </div>

      <div className="text-right font-mono">
        <div className="text-[14px] text-foreground">{formatPrice(item.current_price)}</div>
        {item.day_change_pct != null && (
          <div
            className="text-[12px]"
            style={{ color: item.day_change_pct >= 0 ? "var(--up-c)" : "var(--down-c)" }}
          >
            {item.day_change_pct >= 0 ? "+" : ""}
            {item.day_change_pct.toFixed(2)}%
          </div>
        )}
      </div>

      <div className="text-right font-mono text-[13px] text-[#a9a7a3]">
        {item.market_cap ? `$${formatLargeNumber(item.market_cap)}` : "·"}
      </div>

      <div className="text-right font-mono text-[13px]">
        {rsi == null ? (
          <span className="text-[#6f6f75]">·</span>
        ) : overbought || oversold ? (
          <span
            className="inline-block rounded px-1 py-0.5 text-[11px]"
            style={
              overbought
                ? { background: "oklch(0.35 0.08 70)", color: "oklch(0.9 0.12 80)" }
                : { background: "oklch(0.32 0.08 25)", color: "oklch(0.88 0.12 25)" }
            }
          >
            {overbought ? "OB" : "OS"} {rsi.toFixed(1)}
          </span>
        ) : (
          <span className="text-[#a9a7a3]">{rsi.toFixed(1)}</span>
        )}
      </div>

      <button
        type="button"
        aria-label={`Remove ${item.ticker} from watchlist`}
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
        className="justify-self-end text-[#5a5a60] transition-colors hover:text-[#e8e6e3]"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
