"use client";

import { usePathname, useSearchParams } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { TICKETS_CHANGED_EVENT } from "@/components/shell/events";
import { useAnnounce } from "@/components/shell/status-region";
import type { LoadErrorKind } from "@/lib/error-copy";
import type { TicketSummary } from "@/lib/schemas";
import { filtersToQuery, parseFilters, type QueueFilters } from "@/lib/views";

/**
 * The queue's state, shared by the list and the ticket page (prev/next, "next ticket
 * needing approval"). Reads its filters from the URL; fetches through the BFF route
 * /api/tickets. New tickets from polling never reorder the list: they wait behind a
 * "Show" button (DESIGN 15.2).
 */

type Summary = {
  needs_approval: number;
  replies_failed: number;
  replies_stuck: number;
  /** "00:00" while the daily LLM budget is reached (UTC), else null (D-49). */
  budget_reached_until?: string | null;
};

type QueueState = {
  filters: QueueFilters;
  query: string;
  items: TicketSummary[];
  status: "loading" | "ready" | "error";
  error: LoadErrorKind | null;
  nextCursor: string | null;
  loadingMore: boolean;
  newCount: number;
  summary: Summary | null;
  currentId: string | null;
  collapsed: boolean;
  setCollapsed: (value: boolean) => void;
  reload: () => void;
  loadMore: () => Promise<number>;
  showNew: () => void;
  updateItem: (item: Partial<TicketSummary> & { id: string }) => void;
  neighbours: (id: string) => { previous: TicketSummary | null; next: TicketSummary | null };
  nextNeedingApproval: (afterId: string) => TicketSummary | null;
  ticketHref: (id: string) => string;
};

const QueueContext = createContext<QueueState | null>(null);
const COLLAPSE_KEY = "support-copilot:queue-collapsed";
const POLL_MS = 30_000;

type PageResponse = { items: TicketSummary[]; next_cursor: string | null };

async function fetchPage(query: string, cursor?: string | null): Promise<PageResponse> {
  const params = new URLSearchParams(query.replace(/^\?/, ""));
  if (cursor) params.set("cursor", cursor);
  const response = await fetch(`/api/tickets?${params}`, { cache: "no-store" });
  if (response.status === 401) {
    window.location.assign(
      `/sign-in?reason=expired&next=${encodeURIComponent(location.pathname + location.search)}`,
    );
    throw new QueueError("not_configured");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { error?: LoadErrorKind };
    throw new QueueError(body.error ?? "unknown");
  }
  return (await response.json()) as PageResponse;
}

class QueueError extends Error {
  constructor(readonly kind: LoadErrorKind) {
    super(kind);
  }
}

export function QueueProvider({ children }: { children: ReactNode }) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const announce = useAnnounce();
  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);
  const query = filtersToQuery(filters);
  const currentId = pathname.startsWith("/tickets/") ? (pathname.split("/")[2] ?? null) : null;

  const [items, setItems] = useState<TicketSummary[]>([]);
  const [status, setStatus] = useState<QueueState["status"]>("loading");
  const [error, setError] = useState<LoadErrorKind | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [pending, setPending] = useState<PageResponse | null>(null);
  const [newCount, setNewCount] = useState(0);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [collapsed, setCollapsedState] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const newCountRef = useRef(newCount);
  newCountRef.current = newCount;

  useEffect(() => {
    setCollapsedState(window.localStorage.getItem(COLLAPSE_KEY) === "true");
  }, []);

  const setCollapsed = useCallback((value: boolean) => {
    setCollapsedState(value);
    window.localStorage.setItem(COLLAPSE_KEY, String(value));
  }, []);

  const refreshSummary = useCallback(async () => {
    try {
      const response = await fetch("/api/summary", { cache: "no-store" });
      if (response.ok) setSummary((await response.json()) as Summary);
    } catch {
      // The list shows its own errors; the summary only adds the delivery notice.
    }
  }, []);

  // Load the first page whenever the filters change.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reloadKey forces a reload
  useEffect(() => {
    let cancelled = false;
    setStatus("loading");
    setError(null);
    setPending(null);
    setNewCount(0);
    fetchPage(query)
      .then((page) => {
        if (cancelled) return;
        setItems(page.items);
        setNextCursor(page.next_cursor);
        setStatus("ready");
      })
      .catch((caught: unknown) => {
        if (cancelled) return;
        setError(caught instanceof QueueError ? caught.kind : "unreachable");
        setStatus("error");
      });
    refreshSummary();
    return () => {
      cancelled = true;
    };
  }, [query, reloadKey, refreshSummary]);

  // Poll for new tickets every 30 s and on window focus; never reorder what is shown.
  useEffect(() => {
    if (status !== "ready") return;
    let cancelled = false;
    async function poll() {
      try {
        const page = await fetchPage(query);
        if (cancelled) return;
        const known = new Set(itemsRef.current.map((item) => item.id));
        const fresh = page.items.filter((item) => !known.has(item.id));
        // Update rows already on screen in place (status, reasons), keep their order.
        const byId = new Map(page.items.map((item) => [item.id, item]));
        setItems((current) => current.map((item) => byId.get(item.id) ?? item));
        if (fresh.length > 0) {
          setPending(page);
          if (fresh.length !== newCountRef.current) {
            announce(
              `${fresh.length} new ${fresh.length === 1 ? "ticket" : "tickets"} in the queue.`,
            );
          }
          setNewCount(fresh.length);
        }
      } catch {
        // A failed background poll keeps the current list; the next one may succeed.
      }
      refreshSummary();
    }
    const timer = window.setInterval(poll, POLL_MS);
    window.addEventListener("focus", poll);
    window.addEventListener(TICKETS_CHANGED_EVENT, poll);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", poll);
      window.removeEventListener(TICKETS_CHANGED_EVENT, poll);
    };
  }, [status, query, announce, refreshSummary]);

  const showNew = useCallback(() => {
    if (!pending) return;
    setItems(pending.items);
    setNextCursor(pending.next_cursor);
    setPending(null);
    setNewCount(0);
  }, [pending]);

  const loadMore = useCallback(async () => {
    if (!nextCursor || loadingMore) return 0;
    setLoadingMore(true);
    try {
      const page = await fetchPage(query, nextCursor);
      const known = new Set(itemsRef.current.map((item) => item.id));
      const added = page.items.filter((item) => !known.has(item.id));
      setItems((current) => [...current, ...added]);
      setNextCursor(page.next_cursor);
      announce(`${added.length} more ${added.length === 1 ? "ticket" : "tickets"} loaded.`);
      return added.length;
    } catch {
      announce("More tickets could not be loaded. Try again.");
      return 0;
    } finally {
      setLoadingMore(false);
    }
  }, [nextCursor, loadingMore, query, announce]);

  const updateItem = useCallback((patch: Partial<TicketSummary> & { id: string }) => {
    setItems((current) =>
      current.map((item) => (item.id === patch.id ? { ...item, ...patch } : item)),
    );
  }, []);

  const neighbours = useCallback(
    (id: string) => {
      const index = items.findIndex((item) => item.id === id);
      if (index === -1) return { previous: null, next: null };
      return { previous: items[index - 1] ?? null, next: items[index + 1] ?? null };
    },
    [items],
  );

  const nextNeedingApproval = useCallback(
    (afterId: string) => {
      const index = items.findIndex((item) => item.id === afterId);
      const waiting = (item: TicketSummary) =>
        item.status === "awaiting_approval" && item.id !== afterId;
      return (
        items.slice(index + 1).find(waiting) ??
        items.slice(0, Math.max(index, 0)).find(waiting) ??
        null
      );
    },
    [items],
  );

  const ticketHref = useCallback((id: string) => `/tickets/${id}${query}`, [query]);

  const value = useMemo<QueueState>(
    () => ({
      filters,
      query,
      items,
      status,
      error,
      nextCursor,
      loadingMore,
      newCount,
      summary,
      currentId,
      collapsed,
      setCollapsed,
      reload: () => setReloadKey((key) => key + 1),
      loadMore,
      showNew,
      updateItem,
      neighbours,
      nextNeedingApproval,
      ticketHref,
    }),
    [
      filters,
      query,
      items,
      status,
      error,
      nextCursor,
      loadingMore,
      newCount,
      summary,
      currentId,
      collapsed,
      setCollapsed,
      loadMore,
      showNew,
      updateItem,
      neighbours,
      nextNeedingApproval,
      ticketHref,
    ],
  );

  return <QueueContext.Provider value={value}>{children}</QueueContext.Provider>;
}

export function useQueue(): QueueState {
  const queue = useContext(QueueContext);
  if (!queue) throw new Error("useQueue needs QueueProvider");
  return queue;
}

/** For components that may render outside the queue layout. */
export function useOptionalQueue(): QueueState | null {
  return useContext(QueueContext);
}
