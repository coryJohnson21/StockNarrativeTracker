"use client";

import { useCallback, useEffect, useState } from "react";
import { FileText, Loader2, AlertCircle, Search, X } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { FilingEntry } from "@/components/FilingEntry";
import { getFilings } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { FilingFeedItem, PeriodicForm } from "@/types";

const PAGE_SIZE = 25;

const TABS: { form?: PeriodicForm; label: string }[] = [
  { label: "All" },
  { form: "10-Q", label: "Quarterly (10-Q)" },
  { form: "10-K", label: "Annual (10-K)" },
];

export default function FilingsPage() {
  const [form, setForm] = useState<PeriodicForm | undefined>(undefined);
  const [tickerInput, setTickerInput] = useState("");
  const [ticker, setTicker] = useState("");

  const [filings, setFilings] = useState<FilingFeedItem[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<Record<PeriodicForm, number> | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Any filter change starts the list over from the newest filing.
  const load = useCallback(() => {
    setLoading(true);
    getFilings({ form, ticker: ticker || undefined, limit: PAGE_SIZE })
      .then((r) => {
        setFilings(r.filings);
        setTotal(r.total);
        setCounts(r.counts);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [form, ticker]);

  useEffect(() => { load(); }, [load]);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const r = await getFilings({ form, ticker: ticker || undefined, limit: PAGE_SIZE, offset: filings.length });
      setFilings((prev) => [...prev, ...r.filings]);
      setTotal(r.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load more filings");
    } finally {
      setLoadingMore(false);
    }
  }

  function applyTicker(e: React.FormEvent) {
    e.preventDefault();
    setTicker(tickerInput.trim().toUpperCase());
  }

  function clearTicker() {
    setTickerInput("");
    setTicker("");
  }

  function tabCount(f?: PeriodicForm): number | undefined {
    if (!counts) return undefined;
    return f ? counts[f] : counts["10-Q"] + counts["10-K"];
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight flex items-center gap-2">
          <FileText className="h-7 w-7 text-emerald-400" />
          SEC Filings
        </h1>
        <p className="text-muted-foreground mt-1">
          Quarterly and annual reports from S&amp;P 500 companies, newest first, with the headline numbers
          and an AI summary of each.
        </p>
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5" role="tablist">
          {TABS.map((t) => {
            const active = form === t.form;
            const n = tabCount(t.form);
            return (
              <button
                key={t.label}
                role="tab"
                aria-selected={active}
                onClick={() => setForm(t.form)}
                className={cn(
                  "rounded-full border px-3 py-1 text-sm transition-colors",
                  active
                    ? "border-primary bg-primary/10 text-foreground"
                    : "border-border text-muted-foreground hover:text-foreground"
                )}
              >
                {t.label}
                {n !== undefined && <span className="ml-1.5 tabular-nums opacity-70">{n}</span>}
              </button>
            );
          })}
        </div>

        <form onSubmit={applyTicker} className="flex items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              className="pl-8 w-40 uppercase"
              placeholder="Ticker"
              value={tickerInput}
              onChange={(e) => setTickerInput(e.target.value)}
            />
          </div>
          <Button type="submit" variant="outline" size="sm">Filter</Button>
          {ticker && (
            <Button type="button" variant="ghost" size="sm" onClick={clearTicker} title="Clear ticker filter">
              <X className="h-3.5 w-3.5" />
            </Button>
          )}
        </form>
      </div>

      {loading ? (
        <div className="flex items-center justify-center h-40">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 text-sm text-red-400">
          <AlertCircle className="h-4 w-4" />
          {error}
        </div>
      ) : filings.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {ticker ? `No processed filings for ${ticker}.` : "No processed filings yet."}
          </CardContent>
        </Card>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">
            Showing {filings.length} of {total}
            {ticker ? ` for ${ticker}` : ""}
          </p>
          <Card>
            <CardContent className="p-0">
              <ul className="divide-y">
                {filings.map((f) => (
                  <li key={f.id} className="p-4">
                    <FilingEntry filing={f} ticker={f.ticker} company={f.company} />
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
          {filings.length < total && (
            <div className="flex justify-center">
              <Button variant="outline" onClick={loadMore} disabled={loadingMore}>
                {loadingMore && <Loader2 className="h-4 w-4 animate-spin mr-2" />}
                Load more
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
