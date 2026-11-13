"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Loader2,
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Sparkles,
  RefreshCw,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { getXDigest, getXDigestDays, generateXDigest } from "@/lib/api";
import type { XDigest, XDigestDay } from "@/types";

/** Render an ISO date as a weekday label without the local-timezone shift a bare
 *  `new Date("2026-10-08")` would introduce (that parses as UTC midnight). */
function formatDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    weekday: "long",
    month: "long",
    day: "numeric",
  });
}

function shortDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** The day's AI recap of everything the tracked X feeds said, with a picker for
 *  catching up on recent sessions. Trading days only — the API omits weekends and
 *  market holidays, so the picker never offers a day with no market behind it. */
export function XDailyDigest() {
  const [days, setDays] = useState<XDigestDay[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [digest, setDigest] = useState<XDigest | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getXDigestDays()
      .then((r) => {
        setDays(r.days);
        if (r.days.length && !selected) setSelected(r.days[0].digest_date);
      })
      .catch((e) => setError(e.message));
    // Runs once: the day list is fixed for the session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const load = useCallback((day: string) => {
    setLoading(true);
    getXDigest(day)
      .then((d) => {
        setDigest(d);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (selected) load(selected);
  }, [selected, load]);

  async function handleGenerate(force = false) {
    if (!selected) return;
    setGenerating(true);
    setError(null);
    try {
      const d = await generateXDigest(selected, force);
      setDigest(d);
      setDays((prev) =>
        prev.map((x) => (x.digest_date === selected ? { ...x, has_digest: d.available } : x)),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not write the recap");
    } finally {
      setGenerating(false);
    }
  }

  const idx = days.findIndex((d) => d.digest_date === selected);
  const current = idx >= 0 ? days[idx] : null;
  // days[] is newest-first, so "older" is a higher index.
  const older = idx >= 0 && idx < days.length - 1 ? days[idx + 1] : null;
  const newer = idx > 0 ? days[idx - 1] : null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="min-w-0">
            <CardTitle className="text-base flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-sky-400" />
              Daily recap
            </CardTitle>
            <CardDescription>
              {selected ? formatDay(selected) : "Loading…"}
              {current ? ` · ${current.post_count} post${current.post_count === 1 ? "" : "s"}` : ""}
              {digest?.available && digest.mention_count
                ? ` · ${digest.mention_count} stock mention${digest.mention_count === 1 ? "" : "s"}`
                : ""}
            </CardDescription>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <Button
              variant="outline"
              size="sm"
              title={older ? `Previous session — ${shortDay(older.digest_date)}` : "No earlier session"}
              disabled={!older}
              onClick={() => older && setSelected(older.digest_date)}
            >
              <ChevronLeft className="h-4 w-4" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              title={newer ? `Next session — ${shortDay(newer.digest_date)}` : "No later session"}
              disabled={!newer}
              onClick={() => newer && setSelected(newer.digest_date)}
            >
              <ChevronRight className="h-4 w-4" />
            </Button>
            {digest?.available && (
              <Button
                variant="ghost"
                size="sm"
                title="Rewrite this day's recap"
                disabled={generating}
                onClick={() => handleGenerate(true)}
              >
                {generating ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5" />
                )}
              </Button>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Trading-day strip. Weekends and holidays never appear. */}
        {days.length > 0 && (
          <div className="flex gap-1.5 overflow-x-auto pb-1">
            {[...days].reverse().map((d) => {
              const active = d.digest_date === selected;
              return (
                <button
                  key={d.digest_date}
                  type="button"
                  onClick={() => setSelected(d.digest_date)}
                  title={`${formatDay(d.digest_date)} — ${d.post_count} posts${d.has_digest ? "" : " (no recap yet)"}`}
                  className={`shrink-0 rounded-md border px-2.5 py-1 text-xs transition-colors ${
                    active
                      ? "border-primary bg-primary/10 text-foreground"
                      : "border-input text-muted-foreground hover:border-primary/40"
                  }`}
                >
                  {shortDay(d.digest_date)}
                  <span
                    className={`ml-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle ${
                      d.has_digest ? "bg-emerald-400" : d.post_count > 0 ? "bg-amber-400" : "bg-muted-foreground/30"
                    }`}
                  />
                </button>
              );
            })}
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 text-sm text-red-400">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading recap…
          </div>
        ) : digest?.available && digest.summary ? (
          <>
            {digest.top_tickers.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {digest.top_tickers.slice(0, 10).map((t) => (
                  <Link
                    key={t.ticker}
                    href={`/stocks/${t.ticker}`}
                    className="rounded-md border border-input px-2 py-0.5 text-xs hover:border-primary/50 hover:text-primary transition-colors"
                  >
                    {t.ticker}
                    <span className="text-muted-foreground"> {t.mention_count}</span>
                  </Link>
                ))}
              </div>
            )}
            <div className="space-y-3">
              {digest.summary.split(/\n\s*\n/).map((para, i) => (
                <p key={i} className="text-sm leading-relaxed text-muted-foreground">
                  {para}
                </p>
              ))}
            </div>
            {digest.generated_at && (
              <p className="text-xs text-muted-foreground/70">
                Written from {digest.post_count} ingested post
                {digest.post_count === 1 ? "" : "s"}.
              </p>
            )}
          </>
        ) : (
          <div className="py-6 text-center space-y-3">
            <p className="text-sm text-muted-foreground">
              {current && current.post_count > 0
                ? "No recap written for this session yet."
                : "No posts were ingested on this session."}
            </p>
            {current && current.post_count > 0 && (
              <Button size="sm" onClick={() => handleGenerate(false)} disabled={generating}>
                {generating ? (
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4 mr-2" />
                )}
                Write the recap
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
