"use client";

import { ChartBar, FileText, PaperPlaneTilt, SignOut, Tray } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { signOut } from "@/app/actions/session";
import { cn } from "@/components/ui/cn";
import { clearReplyDrafts } from "@/lib/reply-drafts";
import { InboxCount } from "./inbox-count";

const ITEMS = [
  { href: "/inbox", label: "Inbox", Icon: Tray, match: ["/inbox", "/tickets"] },
  { href: "/stats", label: "Stats", Icon: ChartBar, match: ["/stats"] },
  { href: "/reports", label: "Reports", Icon: FileText, match: ["/reports"] },
  { href: "/test-email", label: "Test email", Icon: PaperPlaneTilt, match: ["/test-email"] },
] as const;

/** Primary navigation (DESIGN 12.1), shared by the sidebar and the mobile drawer. */
export function NavList({
  initialNeedsApproval,
  onNavigate,
}: {
  initialNeedsApproval: number | null;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();
  return (
    <ul className="space-y-0.5">
      {ITEMS.map(({ href, label, Icon, match }) => {
        const current = match.some(
          (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
        );
        return (
          <li key={href}>
            <Link
              href={href}
              onClick={onNavigate}
              aria-current={current ? "page" : undefined}
              className={cn(
                "color-motion flex h-row items-center gap-3 rounded-md border-l-2 px-3 text-body pointer-coarse:min-h-touch",
                current
                  ? "border-l-accent bg-surface-selected font-medium text-fg-on-accent-subtle"
                  : "border-l-transparent text-fg-secondary hover:bg-surface-hover-canvas hover:text-fg",
              )}
            >
              <Icon
                size={20}
                aria-hidden="true"
                className={current ? "text-accent" : "text-icon"}
              />
              <span className="flex-1">{label}</span>
              {href === "/inbox" ? <InboxCount initial={initialNeedsApproval} /> : null}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export function AccountBlock({ name }: { name: string }) {
  return (
    <div className="space-y-2 border-line border-t pt-3">
      <p className="truncate px-3 text-small text-fg-secondary" title={name}>
        Signed in as <span className="font-medium text-fg">{name}</span>
      </p>
      {/* Unsent reply edits stay in this browser tab until sign-out clears them. */}
      <form action={signOut} onSubmit={() => clearReplyDrafts(window.sessionStorage)}>
        <button
          type="submit"
          className="color-motion flex h-control w-full items-center gap-3 rounded-md px-3 text-body text-fg-secondary hover:bg-surface-hover-canvas hover:text-fg pointer-coarse:min-h-touch"
        >
          <SignOut size={16} aria-hidden="true" className="text-icon" />
          Sign out
        </button>
      </form>
    </div>
  );
}

export function Wordmark() {
  return (
    <Link href="/inbox" className="rounded-sm font-semibold text-fg text-heading">
      Support Copilot
    </Link>
  );
}
