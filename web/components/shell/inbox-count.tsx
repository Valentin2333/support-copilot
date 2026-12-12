"use client";

import { useEffect, useState } from "react";
import { TICKETS_CHANGED_EVENT } from "./events";

/**
 * The number of tickets needing approval, beside "Inbox" (DESIGN 12.1). Refreshed on
 * window focus, every 30 s, and when a decision changes a ticket. Plain tabular text.
 */
export function InboxCount({ initial }: { initial: number | null }) {
  const [count, setCount] = useState(initial);

  useEffect(() => {
    let cancelled = false;
    async function refresh() {
      try {
        const response = await fetch("/api/summary", { cache: "no-store" });
        if (!response.ok) return;
        const data = (await response.json()) as { needs_approval?: number };
        if (!cancelled && typeof data.needs_approval === "number") setCount(data.needs_approval);
      } catch {
        // Keep the last known count; the inbox itself shows errors.
      }
    }
    const timer = window.setInterval(refresh, 30_000);
    window.addEventListener("focus", refresh);
    window.addEventListener(TICKETS_CHANGED_EVENT, refresh);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener(TICKETS_CHANGED_EVENT, refresh);
    };
  }, []);

  if (count === null || count === 0) return null;
  return (
    <span className="tabular text-small text-fg-secondary">
      <span aria-hidden="true">{count}</span>
      <span className="sr-only">, {count} need approval</span>
    </span>
  );
}
