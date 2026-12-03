"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, AlertTriangle, ArrowUpDown, Bell, CheckCheck, Loader2, Megaphone, Star } from "lucide-react";
import { StoryCoverageToggle, StoryKindTag, StoryPrice } from "@/components/stories/StoryCard";
import { notifyAlertsChanged } from "@/components/NotificationBell";
import { getAlerts, markAlertRead, markAllAlertsRead } from "@/lib/api";
import { formatStamp, parseUtc, relativeTime } from "@/lib/stories";
import { cn } from "@/lib/utils";
import type { AlertItem, AlertKind, AlertScope, UnreadCounts } from "@/types";

const PAGE = 50;

const KINDS: { key: AlertKind | ""; label: string }[] = [
  { key: "", label: "All" },
  { key: "story", label: "Stories" },
  { key: "signal", label: "Divergences" },
  { key: "label", label: "Signal changes" },
];

const KIND_META: Record<AlertKind, { label: string; Icon: typeof Bell }> = {
  story: { label: "Story", Icon: Megaphone },
  signal: { label: "Divergence", Icon: AlertTriangle },
  label: { label: "Signal change", Icon: ArrowUpDown },
};

function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { key: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex items-center gap-0.5 rounded-sm border border-border p-0.5">
      {options.map(({ key, label }) => (
        <button
          key={key || "all"}
          type="button"
          onClick={() => onChange(key)}
          aria-pressed={value === key}
          className={cn(
            "rounded-[2px] px-2 py-1 font-mono text-[11px] transition-colors whitespace-nowrap",
            value === key ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground"
          )}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function dayLabel(value: string): string {
  const d = parseUtc(value);
  const today = new Date();
  const startOf = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diffDays = Math.round((startOf(today) - startOf(d)) / 86_400_000);
  if (diffDays === 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
}

function AlertRow({ alert, onRead }: { alert: AlertItem; onRead: (id: string) => void }) {
  const { label, Icon } = KIND_META[alert.kind];
  const unread = !alert.read;
  return (
    <li className={cn("relative flex gap-3 px-4 py-3.5", unread && "bg-accent/25")}>
      {unread && (
        <span
          aria-hidden="true"
          className={cn("absolute inset-y-0 left-0 w-[2px]", alert.severity === "alert" ? "bg-down" : "bg-primary/70")}
        />
      )}
      <Icon
        className={cn(
          "mt-0.5 h-4 w-4 shrink-0",
          alert.severity === "alert" ? "text-down" : "text-primary"
        )}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {alert.ticker && (
            <Link
              href={`/stocks/${alert.ticker}`}
              onClick={() => unread && onRead(alert.id)}
              className="font-mono text-[13px] font-bold hover:text-primary"
            >
              {alert.ticker}
            </Link>
          )}
          {alert.company_name && (
            <span className="max-w-[16rem] truncate text-xs text-muted-foreground">{alert.company_name}</span>
          )}
          {alert.in_watchlist && (
            <span className="inline-flex items-center gap-1 text-[10px] uppercase tracking-wide text-primary">
              <Star className="h-3 w-3" /> Watchlist
            </span>
          )}
          <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
            {label}
            {alert.severity === "alert" && <span className="text-down"> · high</span>}
          </span>
          {alert.story && <StoryKindTag kind={alert.story.kind} />}
        </div>
        <p className={cn("mt-1 leading-snug", unread ? "font-medium text-foreground" : "text-foreground/85")}>
          {alert.title}
        </p>
        {alert.detail && <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{alert.detail}</p>}
        {alert.story && (
          <div className="mt-1.5 space-y-1">
            <p className="text-xs text-muted-foreground">
              {alert.story.channel_count} outlets · {alert.story.mention_count} mentions so far · latest{" "}
              {formatStamp(alert.story.last_seen)}
            </p>
            <StoryPrice price={alert.story.price} />
            <StoryCoverageToggle story={alert.story} />
          </div>
        )}
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        <time
          dateTime={parseUtc(alert.event_at).toISOString()}
          title={parseUtc(alert.event_at).toLocaleString()}
          className="font-mono text-[11px] text-muted-foreground"
        >
          {relativeTime(alert.event_at)}
        </time>
        {unread && (
          <button
            type="button"
            onClick={() => onRead(alert.id)}
            className="text-[11px] text-muted-foreground hover:text-foreground"
          >
            Mark read
          </button>
        )}
      </div>
    </li>
  );
}

export default function NotificationsPage() {
  const [scope, setScope] = useState<AlertScope>("all");
  const [kind, setKind] = useState<AlertKind | "">("");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [items, setItems] = useState<AlertItem[]>([]);
  const [counts, setCounts] = useState<UnreadCounts | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const query = useMemo(() => ({ scope, kind: kind || undefined, unreadOnly, limit: PAGE }), [scope, kind, unreadOnly]);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    getAlerts(query)
      .then((r) => {
        setItems(r.items);
        setHasMore(r.has_more);
        setCounts({ unread: r.unread, unread_watchlist: r.unread_watchlist });
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [query]);

  useEffect(load, [load]);

  const loadMore = () => {
    const last = items[items.length - 1];
    if (!last) return;
    setLoadingMore(true);
    getAlerts({ ...query, before: last.event_at })
      .then((r) => {
        setItems((prev) => [...prev, ...r.items]);
        setHasMore(r.has_more);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoadingMore(false));
  };

  const markOne = (id: string) => {
    setItems((prev) => prev.map((a) => (a.id === id ? { ...a, read: true } : a)));
    markAlertRead(id)
      .then((c) => {
        setCounts(c);
        notifyAlertsChanged(c);
      })
      .catch(() => {});
  };

  const markAll = () => {
    setItems((prev) => prev.map((a) => ({ ...a, read: true })));
    markAllAlertsRead(scope)
      .then((c) => {
        const next = { unread: c.unread, unread_watchlist: c.unread_watchlist };
        setCounts(next);
        notifyAlertsChanged(next);
      })
      .catch(() => {});
  };

  // Group by local calendar day, keeping the newest-first order.
  const groups = useMemo(() => {
    const out: { label: string; items: AlertItem[] }[] = [];
    for (const a of items) {
      const label = dayLabel(a.event_at);
      const g = out[out.length - 1];
      if (g && g.label === label) g.items.push(a);
      else out.push({ label, items: [a] });
    }
    return out;
  }, [items]);

  const scopedUnread = scope === "watchlist" ? counts?.unread_watchlist ?? 0 : counts?.unread ?? 0;

  return (
    <div className="mx-auto max-w-4xl">
      <div className="flex flex-wrap items-end justify-between gap-4 pb-3 pt-1">
        <div>
          <h1 className="flex items-center gap-2 text-[18px] font-semibold leading-tight">
            <Bell className="h-4 w-4 text-primary" />
            Notifications
          </h1>
          <p className="font-mono text-[12px] text-muted-foreground">
            {counts ? `${counts.unread} unread · ${counts.unread_watchlist} on your watchlist` : " "}
          </p>
        </div>
        <button
          type="button"
          onClick={markAll}
          disabled={scopedUnread === 0}
          className="inline-flex items-center gap-1.5 rounded-sm border border-border px-2.5 py-1 text-[12px] text-muted-foreground transition-colors hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
        >
          <CheckCheck className="h-3.5 w-3.5" />
          Mark all read
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
        <Segmented
          options={[
            { key: "all" as AlertScope, label: "Everything" },
            { key: "watchlist" as AlertScope, label: "My watchlist" },
          ]}
          value={scope}
          onChange={setScope}
        />
        <Segmented options={KINDS} value={kind} onChange={setKind} />
        <label className="ml-auto inline-flex cursor-pointer items-center gap-2 text-[12px] text-muted-foreground">
          <input
            type="checkbox"
            checked={unreadOnly}
            onChange={(e) => setUnreadOnly(e.target.checked)}
            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
          />
          Unread only
        </label>
      </div>

      {loading ? (
        <div className="flex h-40 items-center justify-center">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 py-6 text-sm text-down">
          <AlertCircle className="h-4 w-4" />
          {error}
        </div>
      ) : items.length === 0 ? (
        <div className="py-16 text-center text-sm text-muted-foreground">
          {unreadOnly ? (
            "You're all caught up."
          ) : scope === "watchlist" ? (
            <>
              Nothing on your watchlist yet. Add names on the{" "}
              <Link href="/watchlist" className="text-foreground underline-offset-2 hover:underline">
                Watchlist
              </Link>{" "}
              to get signal changes and divergences for them.
            </>
          ) : (
            "No notifications yet."
          )}
        </div>
      ) : (
        <div className="space-y-5 pt-4">
          {groups.map((g) => (
            <section key={g.label}>
              <h2 className="mb-1.5 font-mono text-[11px] uppercase tracking-wide text-muted-foreground">{g.label}</h2>
              <ul className="divide-y divide-border overflow-hidden rounded-sm border border-border bg-card">
                {g.items.map((a) => (
                  <AlertRow key={a.id} alert={a} onRead={markOne} />
                ))}
              </ul>
            </section>
          ))}
          {hasMore && (
            <div className="text-center">
              <button
                type="button"
                onClick={loadMore}
                disabled={loadingMore}
                className="inline-flex items-center gap-1.5 text-[12px] text-muted-foreground hover:text-foreground"
              >
                {loadingMore && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Load older
              </button>
            </div>
          )}
        </div>
      )}

      <p className="mt-8 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
        <span className="text-foreground/80">Stories</span> alert when an event about any stock reaches three distinct
        outlets within 72 hours of its first mention. <span className="text-foreground/80">Signal changes</span> and{" "}
        <span className="text-foreground/80">divergences</span> (management vs. market, narrative vs. price, crowding,
        insiders vs. narrative) are raised for your watchlist names.
      </p>
    </div>
  );
}
