"use client";

import { SidebarSimple } from "@phosphor-icons/react/ssr";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { SkipLink } from "@/components/shell/app-chrome";
import { cn } from "@/components/ui/cn";
import { Tooltip } from "@/components/ui/tooltip";
import { useQueue } from "./queue-context";
import { QueuePane } from "./queue-pane";

/**
 * Queue + detail split (DESIGN 12.2). Below 1280 px the queue fills /inbox and the detail
 * fills /tickets/[id] (the queue stays mounted, hidden, for j/k and prev/next). At 1280 px
 * and up both sit side by side, each its own scroll container. The frame clips at 1280 px
 * and up and each scroll container is positioned, so visually hidden (absolutely positioned)
 * text inside them can never make the page itself scroll (DESIGN 12.2).
 */
export function QueueFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const onTicket = pathname.startsWith("/tickets/");
  const { collapsed, setCollapsed } = useQueue();
  const hideQueue = onTicket && collapsed;

  return (
    <div className="xl:relative xl:flex xl:h-app xl:overflow-hidden">
      <SkipLink href="#ticket">Skip to ticket</SkipLink>
      <div
        className={cn(
          "border-line xl:block xl:w-queue xl:shrink-0 xl:border-r 2xl:w-queue-wide",
          onTicket ? "hidden" : "block",
          hideQueue && "xl:hidden",
        )}
      >
        <QueuePane onTicketRoute={onTicket} />
      </div>
      {hideQueue ? (
        <div className="hidden shrink-0 border-line border-r bg-surface p-1 xl:block">
          <Tooltip content="Show queue" shortcut="[" side="bottom">
            <button
              type="button"
              aria-label="Show queue"
              aria-expanded={false}
              aria-keyshortcuts="["
              onClick={() => setCollapsed(false)}
              className="color-motion inline-flex size-control items-center justify-center rounded-md text-icon hover:bg-surface-hover hover:text-fg"
            >
              <SidebarSimple size={16} aria-hidden="true" />
            </button>
          </Tooltip>
        </div>
      ) : null}
      <div
        id="ticket"
        tabIndex={-1}
        data-detail-scroll
        className={cn(
          "relative min-w-0 bg-surface outline-none xl:h-app xl:flex-1 xl:overflow-y-auto",
          onTicket ? "block" : "hidden xl:block",
        )}
      >
        {children}
      </div>
    </div>
  );
}
