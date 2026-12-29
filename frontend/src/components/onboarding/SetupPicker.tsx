"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, Check, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AddTickerField } from "@/components/watchlist/AddTickerField";
import { getOnboardingOptions, getSP500List, startOnboarding } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { OnboardingOptions, OnboardingResult, SP500Company, StockSearchResult } from "@/types";

// These mirror the API: OnboardingRequest's caps, its ticker pattern, and the
// backfill's episodes per show.
const MAX_SECTORS = 5;
const MAX_TICKERS = 20;
const TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,9}$/;
const EPISODES_PER_SHOW = 2;

const plural = (n: number, word: string, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

export function SetupPicker({ onStarted }: { onStarted: (result: OnboardingResult) => void }) {
  const [options, setOptions] = useState<OnboardingOptions | null>(null);
  const [companies, setCompanies] = useState<SP500Company[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [sectors, setSectors] = useState<string[]>([]);
  const [tickers, setTickers] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    getOnboardingOptions()
      .then(setOptions)
      .catch((e) => setLoadError(e.message));
    // Only powers suggestions and the preview; tickers can be typed without it.
    getSP500List()
      .then((r) => setCompanies(r.companies))
      .catch(() => {});
  }, []);

  // Stock search only knows tickers Murmur has already seen, which on a first run
  // is none, so suggestions here come from the S&P 500 list instead.
  const search = useCallback(
    async (q: string): Promise<{ stocks: StockSearchResult[] }> => {
      const needle = q.toLowerCase();
      const byTicker = companies.filter((c) => c.ticker.toLowerCase().startsWith(needle));
      const byName = companies.filter(
        (c) => !byTicker.includes(c) && c.company.toLowerCase().includes(needle)
      );
      return {
        stocks: [...byTicker, ...byName]
          .slice(0, 8)
          .map((c) => ({ ticker: c.ticker, company_name: c.company, sector: c.sector })),
      };
    },
    [companies]
  );

  /** What the picks add up to, by the same rules the API applies: a sector brings
   *  its tickers and shows, a ticker brings only its sector's shows. */
  const plan = useMemo(() => {
    if (!options) return null;
    const bySector = new Map(options.sectors.map((s) => [s.name, s]));
    const byTicker = new Map(companies.map((c) => [c.ticker, c]));
    const allTickers = new Set([...tickers, ...sectors.flatMap((s) => bySector.get(s)?.tickers ?? [])]);
    const feedSectors = [...sectors, ...tickers.map((t) => byTicker.get(t)?.sector ?? "")];
    const feeds = new Map(
      [...options.general_feeds, ...feedSectors.flatMap((s) => bySector.get(s)?.feeds ?? [])].map((f) => [
        f.url,
        f.label,
      ])
    );
    return { tickers: Array.from(allTickers), shows: Array.from(feeds.values()) };
  }, [options, companies, sectors, tickers]);

  function toggleSector(name: string) {
    setError(null);
    setSectors((prev) => (prev.includes(name) ? prev.filter((s) => s !== name) : [...prev, name]));
  }

  function addTicker(raw: string) {
    const ticker = raw.replace(/^\$/, "");
    if (!TICKER_RE.test(ticker)) {
      setError(`"${raw}" doesn't look like a ticker`);
    } else if (tickers.length >= MAX_TICKERS && !tickers.includes(ticker)) {
      setError(`You can add up to ${MAX_TICKERS} tickers here. Add more from the Watchlist later.`);
    } else {
      setError(null);
      setTickers((prev) => (prev.includes(ticker) ? prev : [...prev, ticker]));
    }
  }

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      onStarted(await startOnboarding({ sectors, tickers }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Setup failed");
      setSubmitting(false);
    }
  }

  if (loadError) {
    return (
      <p role="alert" className="flex items-center gap-2 text-[13px] text-down">
        <AlertCircle className="h-4 w-4 shrink-0" />
        Couldn&apos;t load the sectors: {loadError}
      </p>
    );
  }

  if (!options || !plan) {
    return (
      <div className="flex h-32 items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const empty = sectors.length === 0 && tickers.length === 0;

  return (
    <div className="space-y-6">
      <section>
        <div className="flex items-baseline justify-between gap-4 pb-2">
          <h2 className="text-[13px] font-semibold tracking-tight">Sectors</h2>
          <p className="font-mono text-[11px] text-muted-foreground">
            {sectors.length}/{MAX_SECTORS}
          </p>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {options.sectors.map((sector) => {
            const on = sectors.includes(sector.name);
            return (
              <button
                key={sector.name}
                type="button"
                aria-pressed={on}
                disabled={submitting || (!on && sectors.length >= MAX_SECTORS)}
                onClick={() => toggleSector(sector.name)}
                className={cn(
                  "rounded-lg border p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
                  on ? "border-primary bg-primary/10" : "border-border bg-card hover:bg-accent"
                )}
              >
                <span className="flex items-center justify-between gap-2 text-[13px] font-medium">
                  {sector.name}
                  {on && <Check className="h-3.5 w-3.5 shrink-0 text-primary" />}
                </span>
                <span className="mt-1 block font-mono text-[11px] text-muted-foreground">
                  {sector.tickers.join(" ")}
                </span>
                <span className="mt-1 block text-[11px] text-muted-foreground">
                  {sector.feeds.map((f) => f.label).join(", ")}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <section>
        <div className="flex items-baseline justify-between gap-4 pb-2">
          <h2 className="text-[13px] font-semibold tracking-tight">Tickers</h2>
          <p className="font-mono text-[11px] text-muted-foreground">
            {tickers.length}/{MAX_TICKERS}
          </p>
        </div>
        <AddTickerField onAdd={addTicker} adding={submitting} search={search} />
        {tickers.length > 0 && (
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {tickers.map((t) => (
              <li key={t}>
                <button
                  type="button"
                  aria-label={`Remove ${t}`}
                  disabled={submitting}
                  onClick={() => setTickers((prev) => prev.filter((x) => x !== t))}
                  className="flex items-center gap-1.5 rounded-sm border border-border bg-secondary px-2 py-1 font-mono text-[12px] transition-colors hover:bg-accent disabled:opacity-50"
                >
                  {t}
                  <X className="h-3 w-3 text-muted-foreground" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Pinned so the button stays in reach on a phone, where the sector list is
          several screens tall. */}
      <div className="sticky bottom-0 z-20 space-y-2 border-t border-border bg-background py-3">
        {error && (
          <p role="alert" className="flex items-center gap-2 text-[12px] text-down">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            {error}
          </p>
        )}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0 text-[12px] text-muted-foreground">
            {empty ? (
              <p>Pick at least one sector or ticker.</p>
            ) : (
              <>
                <p className="text-foreground">
                  {plural(plan.tickers.length, "ticker")} and {plural(plan.shows.length, "show")}
                </p>
                <p>
                  Pulls 90 days of filings for S&amp;P 500 picks and up to{" "}
                  {plan.shows.length * EPISODES_PER_SHOW} episodes, using OpenAI credits. Anything you
                  already follow is skipped.
                </p>
              </>
            )}
          </div>
          <Button size="sm" className="shrink-0" disabled={empty || submitting} onClick={submit}>
            {submitting && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
            {submitting ? "Setting up" : "Start setup"}
          </Button>
        </div>
      </div>
    </div>
  );
}
