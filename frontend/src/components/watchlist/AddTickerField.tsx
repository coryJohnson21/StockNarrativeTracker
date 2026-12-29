"use client";

import { useEffect, useRef, useState } from "react";
import { Plus, Loader2, Search } from "lucide-react";
import { searchStocks } from "@/lib/api";
import type { StockSearchResult } from "@/types";

/** Typeahead over already-tracked stocks, so adding a ticker is picking a real
 *  company rather than typing a symbol and hoping. Free text is still allowed --
 *  a ticker with no mentions yet legitimately will not appear in search -- but
 *  the backend records whether it resolves, so a bad guess gets flagged in the
 *  list instead of sitting there looking live. */
export function AddTickerField({
  onAdd,
  adding,
  search = searchStocks,
}: {
  onAdd: (ticker: string) => void;
  adding: boolean;
  /** Where suggestions come from. Must be a stable reference: a new one re-runs the search. */
  search?: (q: string) => Promise<{ stocks: StockSearchResult[] }>;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<StockSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(0);

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setResults([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    const handle = setTimeout(() => {
      search(q)
        .then((r) => {
          setResults(r.stocks);
          setHighlighted(0);
        })
        .catch(() => setResults([]))
        .finally(() => setSearching(false));
    }, 250);
    return () => clearTimeout(handle);
  }, [query, search]);

  useEffect(() => {
    function onClickOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  function submit(ticker: string) {
    const t = ticker.trim().toUpperCase();
    if (!t) return;
    onAdd(t);
    setQuery("");
    setResults([]);
    setOpen(false);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    const showing = open && results.length > 0;
    if (e.key === "Enter") {
      e.preventDefault();
      // Enter takes the highlighted suggestion when the dropdown is showing,
      // otherwise the raw text -- so a ticker search has not yet matched is
      // still addable without reaching for the mouse.
      submit(showing ? results[highlighted].ticker : query);
    } else if (!showing) {
      return;
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlighted((i) => (i + 1) % results.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlighted((i) => (i - 1 + results.length) % results.length);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  const showDropdown = open && query.trim().length > 0;

  return (
    <div ref={containerRef} className="relative w-full max-w-[320px]">
      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#6f6f75]" />
        <input
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          placeholder="Add a ticker (e.g. NVDA)"
          aria-label="Add a ticker to your watchlist"
          className="h-8 w-full rounded-sm border border-[#26262a] bg-[#101013] pl-7 pr-16 font-mono text-[12px] text-foreground placeholder:text-[#5a5a60] focus:border-[#3a3a40] focus:outline-none"
        />
        <button
          type="button"
          onClick={() => submit(query)}
          disabled={adding || !query.trim()}
          className="absolute right-1 top-1/2 flex -translate-y-1/2 items-center gap-1 rounded-sm px-2 py-1 font-mono text-[11px] text-[#a9a7a3] transition-colors hover:bg-[#1c1c20] hover:text-foreground disabled:opacity-40 disabled:hover:bg-transparent"
        >
          {adding ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Plus className="h-3 w-3" />
          )}
          ADD
        </button>
      </div>

      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full overflow-hidden rounded-sm border border-[#26262a] bg-[#101013] shadow-lg">
          {results.length === 0 ? (
            <div className="px-3 py-2 text-[12px] text-[#6f6f75]">
              {searching ? "Searching…" : `No match for "${query}" — press Enter to add anyway`}
            </div>
          ) : (
            <ul className="max-h-64 overflow-y-auto py-1">
              {results.map((s, i) => (
                <li key={s.ticker}>
                  <button
                    type="button"
                    onMouseEnter={() => setHighlighted(i)}
                    onClick={() => submit(s.ticker)}
                    className={`flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left transition-colors ${
                      i === highlighted ? "bg-[#1c1c20]" : ""
                    }`}
                  >
                    <span className="font-mono text-[12px] font-semibold text-foreground">
                      {s.ticker}
                    </span>
                    <span className="truncate text-[11px] text-[#7c7c82]">{s.company_name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
