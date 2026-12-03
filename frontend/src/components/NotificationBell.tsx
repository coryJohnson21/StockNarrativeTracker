"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Bell } from "lucide-react";
import { getUnreadAlertCount } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { UnreadCounts } from "@/types";

/** Fired by anything that changes read state, so the badge updates at once
 *  instead of on the next poll. */
export const ALERTS_CHANGED_EVENT = "murmur:alerts-changed";

export function notifyAlertsChanged(counts?: UnreadCounts) {
  window.dispatchEvent(new CustomEvent(ALERTS_CHANGED_EVENT, { detail: counts }));
}

const POLL_MS = 60_000;

export function NotificationBell() {
  const pathname = usePathname();
  const [counts, setCounts] = useState<UnreadCounts | null>(null);

  const refresh = useCallback(() => {
    getUnreadAlertCount().then(setCounts).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const id = window.setInterval(refresh, POLL_MS);
    const onChange = (e: Event) => {
      const detail = (e as CustomEvent<UnreadCounts | undefined>).detail;
      if (detail) setCounts(detail);
      else refresh();
    };
    window.addEventListener(ALERTS_CHANGED_EVENT, onChange);
    return () => {
      window.clearInterval(id);
      window.removeEventListener(ALERTS_CHANGED_EVENT, onChange);
    };
  }, [refresh]);

  // Re-check on navigation too: cheap, and the badge is never a route behind.
  useEffect(refresh, [pathname, refresh]);

  const unread = counts?.unread ?? 0;
  const mine = counts?.unread_watchlist ?? 0;
  const active = pathname === "/notifications";
  const label =
    unread === 0 ? "Notifications" : `Notifications: ${unread} unread${mine ? `, ${mine} on your watchlist` : ""}`;

  return (
    <Link
      href="/notifications"
      aria-label={label}
      title={label}
      className={cn(
        "relative flex h-full items-center border-b-2 px-1 transition-colors",
        active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"
      )}
    >
      <Bell className="h-4 w-4" />
      {unread > 0 && (
        <span
          className={cn(
            "absolute right-[-6px] top-[7px] min-w-[16px] rounded-full px-1 text-center font-mono text-[10px] font-semibold leading-[16px]",
            // Amber when something on the watchlist is waiting; muted otherwise,
            // so a backlog of market-wide stories doesn't shout.
            mine > 0 ? "bg-primary text-primary-foreground" : "bg-secondary text-foreground"
          )}
        >
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </Link>
  );
}
