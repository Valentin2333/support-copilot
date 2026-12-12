"use client";

import {
  ArrowClockwise,
  CaretRight,
  Keyboard,
  MagnifyingGlass,
  SidebarSimple,
} from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { setFocusIntent } from "@/components/shell/focus-intent";
import { PageTitle } from "@/components/shell/page-title";
import { useShortcut, useShortcuts } from "@/components/shell/shortcuts";
import { Button, linkClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Select, TextInput } from "@/components/ui/fields";
import { Kbd } from "@/components/ui/kbd";
import { Notice } from "@/components/ui/notice";
import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { queueBudgetCopy } from "@/lib/budget-copy";
import { loadErrorCopy } from "@/lib/error-copy";
import { formatNumber } from "@/lib/format";
import { CATEGORY_LABEL } from "@/lib/labels";
import { CATEGORIES, type Category } from "@/lib/schemas";
import { useMedia, WIDE } from "@/lib/use-media";
import { useNow } from "@/lib/use-now";
import {
  filtersToQuery,
  MAX_QUERY_CHARS,
  type QueueFilters,
  VIEW_META,
  VIEWS,
  type View,
} from "@/lib/views";
import { useQueue } from "./queue-context";
import { QueueRow } from "./queue-row";

const ORIENTATION_KEY = "support-copilot:orientation-dismissed";

/** The ticket queue (DESIGN 21.2): header with filters, the list, and its states. */
export function QueuePane({ onTicketRoute }: { onTicketRoute: boolean }) {
  const queue = useQueue();
  const router = useRouter();
  const pathname = usePathname();
  const wide = useMedia(WIDE);
  const now = useNow();
  const listRef = useRef<HTMLOListElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const { openHelp } = useShortcuts();
  const { filters } = queue;

  function applyFilters(next: QueueFilters) {
    router.replace(`${pathname}${filtersToQuery(next)}`, { scroll: false });
    listRef.current?.closest("[data-queue-scroll]")?.scrollTo({ top: 0 });
  }

  useShortcut("/", () => searchRef.current?.focus());
  useShortcut("[", () => queue.setCollapsed(!queue.collapsed), wide && onTicketRoute);

  // j / k: open the next ticket at >= 1280 px; move focus between rows below that.
  const move = (step: 1 | -1) => {
    const { items } = queue;
    if (items.length === 0) return;
    if (wide || onTicketRoute) {
      const index = items.findIndex((item) => item.id === queue.currentId);
      const target = items[Math.min(Math.max(index + step, 0), items.length - 1)];
      if (!target || target.id === queue.currentId) return;
      setFocusIntent(wide ? "keep" : "heading");
      router.push(queue.ticketHref(target.id), { scroll: false });
      if (wide) {
        window.requestAnimationFrame(() =>
          listRef.current?.querySelector<HTMLElement>(`[data-ticket-id="${target.id}"]`)?.focus(),
        );
      }
      return;
    }
    const rows = [...(listRef.current?.querySelectorAll<HTMLElement>("[data-queue-row]") ?? [])];
    const focused = rows.indexOf(document.activeElement as HTMLElement);
    const next = rows[focused === -1 ? 0 : Math.min(Math.max(focused + step, 0), rows.length - 1)];
    next?.focus();
  };
  useShortcut("j", () => move(1));
  useShortcut("k", () => move(-1));

  const Heading = onTicketRoute ? "h2" : null;
  const singleStatus = VIEW_META[filters.view].statuses.length === 1;

  return (
    <section
      aria-label="Ticket queue"
      data-queue-scroll
      className="relative flex min-h-0 flex-col bg-surface xl:h-app xl:overflow-y-auto"
    >
      <div className="space-y-3 border-line border-b bg-surface px-4 pt-4 pb-3 md:px-6 xl:sticky xl:top-0 xl:z-(--z-sticky) xl:px-4">
        <div className="flex items-center justify-between gap-2">
          {Heading ? (
            <Heading className="text-heading">Inbox</Heading>
          ) : (
            <PageTitle className="text-page xl:text-heading">Inbox</PageTitle>
          )}
          <div className="hidden items-center gap-1 xl:flex">
            <Tooltip content="Keyboard shortcuts" shortcut="?">
              <button
                type="button"
                aria-label="Keyboard shortcuts"
                aria-keyshortcuts="?"
                onClick={openHelp}
                className="color-motion inline-flex size-control items-center justify-center rounded-md text-icon hover:bg-surface-hover hover:text-fg"
              >
                <Keyboard size={16} aria-hidden="true" />
              </button>
            </Tooltip>
            {onTicketRoute ? (
              <Tooltip content="Hide queue" shortcut="[">
                <button
                  type="button"
                  aria-label="Hide queue"
                  aria-expanded={true}
                  aria-keyshortcuts="["
                  onClick={() => queue.setCollapsed(true)}
                  className="color-motion inline-flex size-control items-center justify-center rounded-md text-icon hover:bg-surface-hover hover:text-fg"
                >
                  <SidebarSimple size={16} aria-hidden="true" />
                </button>
              </Tooltip>
            ) : null}
          </div>
        </div>
        <ViewTabs filters={filters} onChange={applyFilters} pathname={pathname} />
        <FilterControls filters={filters} onChange={applyFilters} searchRef={searchRef} />
        <ActiveFilterSummary
          filters={filters}
          onClear={() => applyFilters({ view: filters.view, category: null, q: "" })}
        />
      </div>

      <div className="flex-1">
        <BudgetNotice />
        <Orientation />
        <DeliveryNotice pathname={pathname} filters={filters} />
        {queue.newCount > 0 ? (
          <div className="border-line border-b px-4 py-2">
            <Button size="sm" onClick={queue.showNew} className="w-full">
              {queue.newCount} new {queue.newCount === 1 ? "ticket" : "tickets"} · Show
            </Button>
          </div>
        ) : null}
        <QueueBody listRef={listRef} now={now} singleStatus={singleStatus} />
      </div>
    </section>
  );
}

function ViewTabs({
  filters,
  onChange,
  pathname,
}: {
  filters: QueueFilters;
  onChange: (next: QueueFilters) => void;
  pathname: string;
}) {
  return (
    <>
      <div className="md:hidden">
        <label htmlFor="queue-view" className="mb-1.5 block font-medium text-body">
          View
        </label>
        <Select
          id="queue-view"
          value={filters.view}
          onChange={(event) => onChange({ ...filters, view: event.target.value as View })}
        >
          {VIEWS.map((view) => (
            <option key={view} value={view}>
              {VIEW_META[view].label}
            </option>
          ))}
        </Select>
      </div>
      <nav aria-label="Queue views" className="hidden md:block">
        <ul className="flex flex-wrap gap-1">
          {VIEWS.map((view) => {
            const current = view === filters.view;
            return (
              <li key={view}>
                <Link
                  href={`${pathname}${filtersToQuery({ ...filters, view })}`}
                  replace
                  scroll={false}
                  aria-current={current ? "page" : undefined}
                  className={cn(
                    "color-motion inline-flex h-control-sm items-center rounded-md border px-2 text-small pointer-coarse:min-h-touch",
                    current
                      ? "border-accent-muted bg-accent-muted font-medium text-fg-on-accent-subtle"
                      : "border-transparent text-fg-secondary hover:bg-surface-hover hover:text-fg",
                  )}
                >
                  {VIEW_META[view].label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}

function FilterControls({
  filters,
  onChange,
  searchRef,
}: {
  filters: QueueFilters;
  onChange: (next: QueueFilters) => void;
  searchRef: React.RefObject<HTMLInputElement | null>;
}) {
  const [text, setText] = useState(filters.q);
  const wide = useMedia(WIDE);
  const latest = useRef(filters);
  latest.current = filters;

  useEffect(() => setText(filters.q), [filters.q]);

  useEffect(() => {
    if (text.trim() === latest.current.q) return;
    const timer = window.setTimeout(() => onChange({ ...latest.current, q: text.trim() }), 300);
    return () => window.clearTimeout(timer);
  }, [text, onChange]);

  // Rendered twice (inside "Filters" below 768 px, inline above), so each copy has its own id.
  // The wrapper sizes the field; the select fills it, so its value is always readable.
  const categorySelect = (id: string) => (
    <>
      <label htmlFor={id} className="mb-1.5 block font-medium text-body">
        Category
      </label>
      <Select
        id={id}
        value={filters.category ?? ""}
        onChange={(event) =>
          onChange({ ...filters, category: (event.target.value || null) as Category | null })
        }
      >
        <option value="">All categories</option>
        {CATEGORIES.map((category) => (
          <option key={category} value={category}>
            {CATEGORY_LABEL[category]}
          </option>
        ))}
      </Select>
    </>
  );

  // Below 768 px the search label is visually hidden (icon + placeholder) and the category
  // sits under "Filters". From 768 px both share one row with visible labels: search takes
  // the room at 768 to 1279 px, and in the narrow queue column at 1280 px and up each takes
  // half (DESIGN 15.2, D-45). There the visible label is "Search"; the accessible name stays
  // "Search subject or email".
  return (
    <div className="flex flex-col gap-2 md:flex-row md:items-end md:gap-3 xl:gap-2">
      <div className="min-w-0 flex-1 xl:basis-1/2">
        <label
          htmlFor="queue-search"
          className="sr-only md:not-sr-only md:mb-1.5 md:block md:font-medium md:text-body"
        >
          Search<span className="xl:sr-only"> subject or email</span>
        </label>
        <div className="relative">
          <MagnifyingGlass
            size={16}
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-icon"
          />
          <TextInput
            ref={searchRef}
            id="queue-search"
            type="search"
            inputMode="search"
            autoComplete="off"
            placeholder={wide ? "Subject or email" : "Search subject or email"}
            maxLength={MAX_QUERY_CHARS}
            aria-keyshortcuts="/"
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") onChange({ ...filters, q: text.trim() });
              if (event.key === "Escape" && text) {
                event.preventDefault();
                setText("");
              }
            }}
            className="pl-10"
          />
        </div>
      </div>
      <details className="group md:hidden">
        <summary className="inline-flex h-control items-center rounded-md px-1 text-body text-fg-accent pointer-coarse:min-h-touch">
          Filters{filters.category ? " (1)" : ""}
        </summary>
        <div className="pt-2">{categorySelect("queue-category-compact")}</div>
      </details>
      <div
        data-testid="queue-category-field"
        className="hidden min-w-0 md:block md:basis-1/3 md:shrink-0 xl:shrink xl:basis-1/2"
      >
        {categorySelect("queue-category")}
      </div>
    </div>
  );
}

function ActiveFilterSummary({ filters, onClear }: { filters: QueueFilters; onClear: () => void }) {
  const queue = useQueue();
  if (!filters.category && !filters.q) return null;
  const count = queue.status === "ready" ? queue.items.length : null;
  const parts = [
    count === null
      ? "Searching…"
      : queue.nextCursor
        ? `Showing ${formatNumber(count)} so far`
        : `Showing ${formatNumber(count)} ${count === 1 ? "ticket" : "tickets"}`,
    filters.category ? CATEGORY_LABEL[filters.category] : null,
    filters.q ? `“${filters.q}”` : null,
  ].filter(Boolean);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-fg-secondary">
      <p className="tabular wrap-anywhere">{parts.join(" · ")}</p>
      <button type="button" onClick={onClear} className={cn(linkClasses, "text-small")}>
        Clear filters
      </button>
    </div>
  );
}

const ORIENTATION_STEPS = (
  <ol className="list-decimal space-y-0.5 pl-5">
    <li>A customer email arrives and becomes a ticket.</li>
    <li>The AI classifies it, looks up the order and drafts a reply that cites store policies.</li>
    <li>Anything involving money, complaints or doubt waits here for your approval.</li>
  </ol>
);

/**
 * First-visit orientation (DESIGN 21.2, D-38). At 768 px and up it is a full notice; below
 * that it starts collapsed to its heading as a disclosure button, so the first ticket stays
 * above the fold on a phone.
 */
function Orientation() {
  const [visible, setVisible] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => setVisible(window.localStorage.getItem(ORIENTATION_KEY) !== "true"), []);
  if (!visible) return null;

  const dismiss = (
    <Button
      size="sm"
      variant="ghost"
      onClick={() => {
        window.localStorage.setItem(ORIENTATION_KEY, "true");
        setVisible(false);
      }}
    >
      Dismiss
    </Button>
  );
  const testEmailLink = (
    <Link href="/test-email" className={linkClasses}>
      Send a test email
    </Link>
  );

  return (
    <div data-testid="orientation" className="border-line border-b px-4 py-2 md:py-4">
      <div className="md:hidden">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={open}
            aria-controls="orientation-compact"
            onClick={() => setOpen((value) => !value)}
            className="color-motion -mx-1 inline-flex min-h-6 items-center gap-1.5 rounded-sm px-1 text-left font-semibold text-body hover:bg-surface-hover pointer-coarse:min-h-touch"
          >
            <CaretRight
              size={16}
              aria-hidden="true"
              className={cn("caret-motion shrink-0 text-icon", open && "rotate-90")}
            />
            How Support Copilot works
          </button>
          {dismiss}
        </div>
        <div id="orientation-compact" hidden={!open} className="pt-2 pb-2">
          <Notice tone="neutral" headingLevel={null} action={testEmailLink}>
            {ORIENTATION_STEPS}
          </Notice>
        </div>
      </div>
      <div className="hidden md:block">
        <Notice
          tone="neutral"
          title="How Support Copilot works"
          headingLevel={null}
          action={
            <>
              {testEmailLink}
              {dismiss}
            </>
          }
        >
          {ORIENTATION_STEPS}
        </Notice>
      </div>
    </div>
  );
}

/**
 * The daily LLM budget is used up (DESIGN 20.3, D-49): a compact attention notice, one visible
 * line, the rest for screen readers. Not shown in mock mode or when the state is unknown.
 */
function BudgetNotice() {
  const { summary } = useQueue();
  const until = summary?.budget_reached_until;
  if (!until) return null;
  const copy = queueBudgetCopy(until);
  return (
    <div data-testid="budget-notice" className="border-line border-b px-4 py-2">
      <Notice tone="attention" compact>
        {copy.visible}
        <span className="sr-only">{copy.hidden}</span>
      </Notice>
    </div>
  );
}

/**
 * Failed or stuck replies (DESIGN 12.1, D-38, D-45): one visible line in a compact notice. The
 * rest of the sentence is read by screen readers only. In the All view there is no link.
 */
function DeliveryNotice({ pathname, filters }: { pathname: string; filters: QueueFilters }) {
  const { summary } = useQueue();
  if (!summary) return null;
  const count = summary.replies_failed + summary.replies_stuck;
  if (count === 0) return null;
  const notSent = count === 1 ? "1 reply not sent." : `${formatNumber(count)} replies not sent.`;
  const showAll: QueueFilters = { view: "all", category: null, q: "" };
  return (
    <div data-testid="delivery-notice" className="border-line border-b px-4 py-2">
      <Notice tone="danger" icon="WarningCircle" compact>
        {notSent}{" "}
        {filters.view === "all" ? (
          "Look for “Send failed”."
        ) : (
          <>
            <Link
              href={`${pathname}${filtersToQuery(showAll)}`}
              replace
              scroll={false}
              className={linkClasses}
            >
              Show all tickets
            </Link>
            <span className="sr-only">
              {" "}
              {count === 1 ? "Its ticket is" : "Their tickets are"} marked “Send failed” in the
              queue.
            </span>
          </>
        )}
      </Notice>
    </div>
  );
}

function QueueBody({
  listRef,
  now,
  singleStatus,
}: {
  listRef: React.RefObject<HTMLOListElement | null>;
  now: number;
  singleStatus: boolean;
}) {
  const queue = useQueue();
  const loadMoreRef = useRef<HTMLButtonElement>(null);
  const { filters } = queue;
  const viewLabel = VIEW_META[filters.view].label;

  if (queue.status === "loading") {
    return (
      <SkeletonRegion label="Loading tickets">
        <ul>
          {Array.from({ length: 8 }, (_, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: static placeholders
            <li key={index} className="space-y-2 border-line border-b px-4 py-3">
              <span className="flex justify-between gap-4">
                <SkeletonBlock className="h-4 w-2/5" />
                <SkeletonBlock className="h-3 w-12" />
              </span>
              <SkeletonBlock className="h-3 w-3/4" />
              <span className="flex gap-2">
                <SkeletonBlock className="h-5 w-1/4" />
                <SkeletonBlock className="h-5 w-16" />
              </span>
            </li>
          ))}
        </ul>
      </SkeletonRegion>
    );
  }

  if (queue.status === "error") {
    const copy = loadErrorCopy(queue.error ?? "unknown");
    return (
      <div className="p-4">
        <Notice
          tone="danger"
          title={copy.title}
          headingLevel={null}
          alert
          action={
            <Button
              size="sm"
              onClick={queue.reload}
              icon={<ArrowClockwise size={16} aria-hidden="true" />}
            >
              Try again
            </Button>
          }
        >
          {copy.body}
        </Notice>
      </div>
    );
  }

  if (queue.items.length === 0) {
    return <EmptyQueue filters={filters} viewLabel={viewLabel} />;
  }

  return (
    <>
      <ol ref={listRef} aria-label={`${viewLabel} tickets`}>
        {queue.items.map((ticket, index) => (
          <QueueRow
            key={ticket.id}
            ticket={ticket}
            index={index}
            href={queue.ticketHref(ticket.id)}
            selected={ticket.id === queue.currentId}
            showStatus={!singleStatus || filters.view === "failed"}
            waiting={filters.view === "needs-approval"}
            now={now}
          />
        ))}
      </ol>
      <div className="px-4 py-4">
        {queue.nextCursor ? (
          <Button
            ref={loadMoreRef}
            className="w-full"
            loading={queue.loadingMore}
            onClick={async (event) => {
              const fromKeyboard = event.detail === 0;
              const before = queue.items.length;
              const added = await queue.loadMore();
              if (fromKeyboard && added > 0) {
                window.requestAnimationFrame(() =>
                  listRef.current
                    ?.querySelector<HTMLElement>(`[data-queue-row="${before}"]`)
                    ?.focus(),
                );
              }
            }}
          >
            Load more
          </Button>
        ) : (
          <p className="text-center text-small text-fg-tertiary">
            That&rsquo;s all {formatNumber(queue.items.length)}{" "}
            {queue.items.length === 1 ? "ticket" : "tickets"}.
          </p>
        )}
      </div>
      <p className="hidden px-4 pb-4 text-caption text-fg-tertiary keys:block">
        <Kbd>j</Kbd> <Kbd>k</Kbd> move through the queue
      </p>
    </>
  );
}

function EmptyQueue({ filters, viewLabel }: { filters: QueueFilters; viewLabel: string }) {
  const filtered = Boolean(filters.category || filters.q);
  const base = "space-y-3 px-4 py-10 text-center text-body text-fg-secondary";
  if (filtered) {
    const what = filters.q
      ? `No tickets match “${filters.q}”${filters.category ? ` in ${CATEGORY_LABEL[filters.category]}` : ""} in ${viewLabel}.`
      : `No ${CATEGORY_LABEL[filters.category as Category]} tickets in ${viewLabel}.`;
    return (
      <div className={base}>
        <p className="wrap-anywhere">{what}</p>
        <Link
          href={`?${new URLSearchParams(filters.view === "needs-approval" ? {} : { view: filters.view })}`}
          replace
          className={linkClasses}
        >
          Clear filters
        </Link>
      </div>
    );
  }
  if (filters.view === "all") {
    return (
      <div className={base}>
        <p>
          No tickets yet. Tickets arrive from the email workflow, or you can create one with a test
          email.
        </p>
        <Link href="/test-email" className={linkClasses}>
          Send a test email
        </Link>
      </div>
    );
  }
  return (
    <div className={base}>
      <p>
        {filters.view === "needs-approval"
          ? "Nothing needs your approval. New emails that involve money, complaints or anything the AI cannot answer on its own will appear here."
          : `No ${viewLabel.toLowerCase()} tickets.`}
      </p>
      <Link href="?view=all" replace className={linkClasses}>
        View all tickets
      </Link>
    </div>
  );
}
