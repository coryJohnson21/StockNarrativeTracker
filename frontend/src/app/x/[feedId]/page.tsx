"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import {
  ArrowLeft,
  Loader2,
  AlertCircle,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  ExternalLink,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getXFeedDetail, getSourceExtractions, getXFeedTrackRecord, pollXFeedNow } from "@/lib/api";
import type { SourceExtractions } from "@/lib/api";
import { timeAgo } from "@/lib/utils";
import type { XFeedDetail, XPost } from "@/types";
import { ExtractionDetailGrid } from "@/components/ExtractionDetailGrid";
import { TrackRecordPanel } from "@/components/TrackRecordPanel";
import { RedditTopTickers } from "@/components/RedditTopTickers";

const statusVariant: Record<string, "default" | "secondary" | "bullish" | "bearish" | "neutral"> = {
  completed: "bullish",
  processing: "neutral",
  pending: "secondary",
  failed: "bearish",
};

function PostDetail({ sourceId }: { sourceId: string }) {
  const [data, setData] = useState<SourceExtractions | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getSourceExtractions(sourceId)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [sourceId]);

  if (loading) return (
    <div className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" /> Loading breakdown…
    </div>
  );
  if (error) return <p className="py-4 text-sm text-red-400">{error}</p>;
  if (!data) return null;

  return (
    <div className="pt-4">
      <ExtractionDetailGrid calls={data.calls} stocks={data.stocks} themes={data.themes} />
    </div>
  );
}

function PostRow({ post }: { post: XPost }) {
  const [expanded, setExpanded] = useState(false);
  const canExpand = post.status === "completed";
  const posted = post.published_at || post.created_at;

  return (
    <Card>
      <CardContent className="p-4">
        <div
          className={`flex items-start justify-between gap-4 ${canExpand ? "cursor-pointer" : ""}`}
          onClick={() => canExpand && setExpanded((v) => !v)}
        >
          <div className="min-w-0 flex-1">
            <p className="font-medium">{post.title || "Untitled"}</p>
            <div className="flex items-center gap-2 mt-1 text-xs text-muted-foreground">
              {posted && <span>{timeAgo(posted)}</span>}
              <Badge variant={statusVariant[post.status] || "secondary"} className="w-24 justify-center">
                {post.status}
              </Badge>
              {post.like_count != null && post.like_count > 0 ? (
                <span>{post.like_count.toLocaleString()} likes</span>
              ) : null}
              {post.url && (
                <a
                  href={post.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-0.5 hover:text-primary"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ExternalLink className="h-3 w-3" />
                  View on X
                </a>
              )}
            </div>
            {post.error_message && <p className="text-xs text-red-400 mt-1">{post.error_message}</p>}
            {post.summary && (
              <p className="text-sm text-muted-foreground mt-2 leading-relaxed">{post.summary}</p>
            )}
          </div>
          {canExpand && (
            <button
              type="button"
              className="text-xs text-primary flex items-center gap-0.5 shrink-0 mt-0.5"
              onClick={(e) => {
                e.stopPropagation();
                setExpanded((v) => !v);
              }}
            >
              {expanded ? (
                <>Hide details <ChevronUp className="h-3 w-3" /></>
              ) : (
                <>View details <ChevronDown className="h-3 w-3" /></>
              )}
            </button>
          )}
        </div>
        {expanded && <PostDetail sourceId={post.id} />}
      </CardContent>
    </Card>
  );
}

export default function XFeedDetailPage() {
  const params = useParams();
  const feedId = params.feedId as string;

  const [feed, setFeed] = useState<XFeedDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [pollMessage, setPollMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!feedId) return;
    getXFeedDetail(feedId)
      .then(setFeed)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [feedId]);

  async function handleRefresh() {
    setRefreshing(true);
    setPollMessage(null);
    try {
      await pollXFeedNow(feedId);
      setPollMessage("Fetching new posts in the background — reload in a minute to see them.");
    } catch (e) {
      setPollMessage(e instanceof Error ? e.message : "Poll failed");
    } finally {
      setRefreshing(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error || !feed) {
    return (
      <div className="space-y-4">
        <Link href="/x" className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1">
          <ArrowLeft className="h-4 w-4" /> Back to X
        </Link>
        <div className="flex items-center gap-2 text-sm text-red-400">
          <AlertCircle className="h-4 w-4" />
          {error || "Feed not found"}
        </div>
      </div>
    );
  }

  const completed = feed.posts.filter((p) => p.status === "completed").length;
  const externalUrl =
    feed.kind === "account"
      ? `https://x.com/${feed.value}`
      : `https://x.com/search?q=${encodeURIComponent(feed.value)}`;

  return (
    <div className="space-y-6">
      <Link href="/x" className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1">
        <ArrowLeft className="h-4 w-4" /> Back to X
      </Link>

      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="min-w-0">
          <h1 className="text-3xl font-bold tracking-tight truncate">{feed.label}</h1>
          <p className="text-muted-foreground mt-1">
            {feed.kind === "account" ? "Account" : "Search"} ·{" "}
            {feed.post_count} post{feed.post_count === 1 ? "" : "s"} ingested
            {completed !== feed.post_count && ` · ${completed} processed`}
            {feed.last_polled_at && ` · last checked ${timeAgo(feed.last_polled_at)}`}
            {" · polled automatically every 4 hours"}
          </p>
          {feed.kind === "search" && (
            <p className="text-xs text-muted-foreground mt-1 font-mono">{feed.value}</p>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <a href={externalUrl} target="_blank" rel="noopener noreferrer">
            <Button variant="outline" size="sm">
              <ExternalLink className="h-4 w-4 mr-2" />
              Open on X
            </Button>
          </a>
          <Button variant="outline" size="sm" onClick={handleRefresh} disabled={refreshing}>
            {refreshing ? (
              <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4 mr-2" />
            )}
            Poll now
          </Button>
        </div>
      </div>
      {pollMessage && <p className="text-xs text-muted-foreground">{pollMessage}</p>}

      <RedditTopTickers
        tickers={feed.top_tickers}
        iconClassName="text-sky-400"
        title={`Most mentioned by ${feed.label}`}
        description="Tickers named across every post ingested from this feed, with the average sentiment of those mentions."
      />

      <TrackRecordPanel
        feedId={feedId}
        label={feed.label}
        fetchTrackRecord={getXFeedTrackRecord}
        itemNoun="post"
      />

      <div className="space-y-3">
        <h2 className="text-lg font-semibold">Posts</h2>
        {feed.posts.length === 0 ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              No posts ingested yet. Hit “Poll now” to fetch this feed&apos;s recent posts.
            </CardContent>
          </Card>
        ) : (
          feed.posts.map((post) => <PostRow key={post.id} post={post} />)
        )}
      </div>
    </div>
  );
}
