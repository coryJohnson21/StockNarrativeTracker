"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Loader2,
  AlertCircle,
  Plus,
  Trash2,
  RefreshCw,
  ChevronRight,
  CheckCircle2,
  KeyRound,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getXOverview, getXStatus, addXFeed, removeXFeed, pollXFeedNow } from "@/lib/api";
import { timeAgo } from "@/lib/utils";
import type { XOverview, XStatus, XFeedKind } from "@/types";
import { RedditTopTickers } from "@/components/RedditTopTickers";
import { XDailyDigest } from "@/components/XDailyDigest";
import { IngestionPauseToggle, IngestionPausedBanner } from "@/components/IngestionPauseToggle";

/** The X logo isn't in lucide, so it's inlined. */
function XLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor" className={className}>
      <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
    </svg>
  );
}

export default function XPage() {
  const [data, setData] = useState<XOverview | null>(null);
  const [status, setStatus] = useState<XStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [kind, setKind] = useState<XFeedKind>("account");
  const [value, setValue] = useState("");
  const [label, setLabel] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  const [pollingId, setPollingId] = useState<string | null>(null);
  const [pollMessage, setPollMessage] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    getXOverview()
      .then((r) => {
        setData(r);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  // The token probe spends an API read, so it runs only when asked rather than
  // on every page view.
  async function handleCheckToken() {
    setChecking(true);
    try {
      setStatus(await getXStatus());
    } catch (err) {
      setStatus({
        configured: false,
        ok: false,
        detail: err instanceof Error ? err.message : "Check failed",
        rate_limited: false,
      });
    } finally {
      setChecking(false);
    }
  }

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!value.trim()) return;
    setAdding(true);
    setAddError(null);
    try {
      await addXFeed(value.trim(), kind, label.trim() || undefined);
      setValue("");
      setLabel("");
      load();
    } catch (err) {
      setAddError(err instanceof Error ? err.message : "Could not add feed");
    } finally {
      setAdding(false);
    }
  }

  async function handleRemove(id: string, feedLabel: string) {
    if (!confirm(`Stop tracking ${feedLabel}? Already-ingested posts are kept.`)) return;
    try {
      await removeXFeed(id);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove feed");
    }
  }

  async function handlePollNow(id: string) {
    setPollingId(id);
    setPollMessage(null);
    try {
      await pollXFeedNow(id);
      setPollMessage("Fetching new posts in the background — refresh in a minute to see results.");
    } catch (err) {
      setPollMessage(err instanceof Error ? err.message : "Poll failed");
    } finally {
      setPollingId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
        <h1 className="text-3xl font-bold tracking-tight flex items-center gap-2">
          <XLogo className="h-6 w-6" />
          X Feeds
        </h1>
        <p className="text-muted-foreground mt-1">
          Tracked accounts and searches, and what X has been talking about
          {data ? ` · ${data.total_posts} source${data.total_posts === 1 ? "" : "s"} ingested` : ""}
        </p>
        </div>
        {data && (
          <IngestionPauseToggle
            platform="x"
            paused={data.paused}
            onChange={(paused) => setData((d) => (d ? { ...d, paused } : d))}
          />
        )}
      </div>

      {loading && !data ? (
        <div className="flex items-center justify-center h-40">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 text-sm text-red-400">
          <AlertCircle className="h-4 w-4" />
          {error}
        </div>
      ) : data ? (
        <>
          {data.paused && <IngestionPausedBanner />}

          {/* Setup. X serves nothing without a token, so there is no degraded
              mode to fall back to the way Reddit has its public Atom feed. */}
          {!data.configured && (
            <Card className="border-amber-500/40">
              <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                  <KeyRound className="h-4 w-4 text-amber-400" />
                  Connect your X developer account
                </CardTitle>
                <CardDescription>
                  X requires an API bearer token to read posts — there&apos;s no anonymous fallback.
                  You can add feeds now, but polling stays disabled until a token is set.
                  Reads are billed per post, so cost tracks how much your accounts post, not how
                  often Murmur checks.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <ol className="list-decimal ml-5 space-y-2 text-muted-foreground">
                  <li>
                    Go to{" "}
                    <a
                      href="https://developer.x.com/en/portal/dashboard"
                      target="_blank"
                      rel="noreferrer"
                      className="text-primary hover:underline"
                    >
                      developer.x.com
                    </a>{" "}
                    and sign in with the X account you want to read as.
                  </li>
                  <li>
                    Create a Project, then an App inside it. X is{" "}
                    <strong className="text-foreground">pay-per-use</strong> — buy prepaid credits
                    under Billing. Post reads run about $0.005 each.
                  </li>
                  <li>
                    Open your App → <strong className="text-foreground">Keys and tokens</strong> →
                    generate the <strong className="text-foreground">Bearer Token</strong> and copy
                    it. It&apos;s shown only once.
                  </li>
                  <li>
                    Add it to <code className="text-foreground">backend/.env</code> as{" "}
                    <code className="text-foreground">X_BEARER_TOKEN=...</code>, then restart the
                    backend.
                  </li>
                </ol>
                <div className="rounded-md bg-muted p-3 font-mono text-xs overflow-x-auto">
                  X_BEARER_TOKEN=AAAAAAAAAAAAAAAAAAAAA...
                </div>
              </CardContent>
            </Card>
          )}

          {/* Token health. Spends one API read, so it is on demand. */}
          <Card>
            <CardContent className="p-4 flex items-center justify-between gap-3 flex-wrap">
              <div className="min-w-0">
                <p className="text-sm font-medium flex items-center gap-2">
                  {data.configured ? (
                    <>
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      Bearer token configured
                    </>
                  ) : (
                    <>
                      <AlertCircle className="h-4 w-4 text-amber-400" />
                      No bearer token configured
                    </>
                  )}
                </p>
                {status && (
                  <p
                    className={`text-xs mt-1 ${
                      status.ok ? "text-emerald-400" : status.rate_limited ? "text-amber-400" : "text-red-400"
                    }`}
                  >
                    {status.detail}
                  </p>
                )}
              </div>
              <Button variant="outline" size="sm" onClick={handleCheckToken} disabled={checking}>
                {checking ? (
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                ) : (
                  <KeyRound className="h-4 w-4 mr-2" />
                )}
                Test connection
              </Button>
            </CardContent>
          </Card>

          {/* The day's story, first — the panels below are the supporting detail. */}
          <XDailyDigest />

          <RedditTopTickers
            tickers={data.top_tickers_7d}
            rank
            iconClassName="text-sky-400"
            title={`Top tickers · last ${data.trailing_days} days`}
            description="The three tickers mentioned most across every tracked X feed over the past week."
            emptyMessage={`No tickers mentioned in the last ${data.trailing_days} days. Poll a feed below to pull in fresh posts.`}
          />

          {/* Add a feed */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Track an account or search</CardTitle>
              <CardDescription>
                Posts are fetched every 4 hours and each post is analyzed on its own, so mention
                counts are counts of real posts and every mention carries that post&apos;s own
                context. Retweets are skipped. X mentions carry less weight in sentiment scoring
                than news or filings.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleAdd} className="space-y-3">
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant={kind === "account" ? "default" : "outline"}
                    size="sm"
                    onClick={() => setKind("account")}
                  >
                    Account
                  </Button>
                  <Button
                    type="button"
                    variant={kind === "search" ? "default" : "outline"}
                    size="sm"
                    onClick={() => setKind("search")}
                  >
                    Search query
                  </Button>
                </div>

                <div className="flex items-end gap-3 flex-wrap">
                  <div className="flex-1 min-w-[220px]">
                    <label className="text-sm font-medium mb-1.5 block">
                      {kind === "account" ? "Handle" : "Query"}
                    </label>
                    {kind === "account" ? (
                      <div className="flex items-center">
                        <span className="inline-flex items-center px-2.5 h-9 rounded-l-md border border-r-0 border-input bg-muted text-muted-foreground text-sm">
                          @
                        </span>
                        <Input
                          className="rounded-l-none"
                          placeholder="jimcramer"
                          value={value}
                          onChange={(e) => setValue(e.target.value.replace(/^@/, ""))}
                          required
                        />
                      </div>
                    ) : (
                      <Input
                        placeholder="$NVDA OR $AMD"
                        value={value}
                        onChange={(e) => setValue(e.target.value)}
                        required
                      />
                    )}
                  </div>
                  {kind === "search" && (
                    <div className="flex-1 min-w-[180px]">
                      <label className="text-sm font-medium mb-1.5 block">Label</label>
                      <Input
                        placeholder="Semis chatter"
                        value={label}
                        onChange={(e) => setLabel(e.target.value)}
                      />
                    </div>
                  )}
                  <Button type="submit" disabled={adding || !value.trim()}>
                    {adding ? (
                      <Loader2 className="h-4 w-4 animate-spin mr-2" />
                    ) : (
                      <Plus className="h-4 w-4 mr-2" />
                    )}
                    Track
                  </Button>
                </div>
              </form>
              {kind === "search" && (
                <p className="text-xs text-muted-foreground mt-2">
                  Supports X&apos;s search operators — cashtags like{" "}
                  <code>$NVDA</code>, <code>from:</code>, <code>min_faves:</code>. The recent-search
                  endpoint only reaches back 7 days.
                </p>
              )}
              {addError && (
                <div className="flex items-center gap-2 text-sm text-red-400 mt-3">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  {addError}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Feed cards */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">
                Tracked{data.feeds.length > 0 ? ` (${data.feeds.length})` : ""}
              </h2>
              <Button variant="outline" size="sm" onClick={load}>
                <RefreshCw className="h-4 w-4 mr-2" />
                Refresh
              </Button>
            </div>
            {pollMessage && <p className="text-xs text-muted-foreground">{pollMessage}</p>}

            {data.feeds.length === 0 ? (
              <Card>
                <CardContent className="py-10 text-center text-sm text-muted-foreground">
                  No X feeds tracked yet. Add an account or search above to start ingesting posts.
                </CardContent>
              </Card>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2">
                {data.feeds.map((feed) => (
                  <Card key={feed.id} className="transition-colors hover:border-primary/40">
                    <CardContent className="p-4 flex items-start justify-between gap-3">
                      <Link href={`/x/${feed.id}`} className="min-w-0 flex-1 group">
                        <p className="font-medium flex items-center gap-1 group-hover:text-primary transition-colors truncate">
                          {feed.label}
                          <ChevronRight className="h-4 w-4 opacity-50 shrink-0" />
                        </p>
                        <p className="text-xs text-muted-foreground mt-1">
                          {feed.kind === "account" ? "Account" : "Search"} ·{" "}
                          {feed.post_count} post{feed.post_count === 1 ? "" : "s"} ingested
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {feed.last_polled_at
                            ? `Last checked ${timeAgo(feed.last_polled_at)}`
                            : "Not polled yet"}
                        </p>
                      </Link>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          title={data.configured ? "Poll now" : "Add a bearer token to poll"}
                          onClick={() => handlePollNow(feed.id)}
                          disabled={pollingId === feed.id || !data.configured}
                        >
                          {pollingId === feed.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="h-3.5 w-3.5" />
                          )}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          title="Stop tracking"
                          onClick={() => handleRemove(feed.id, feed.label)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
