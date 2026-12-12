"use client";

import { ArrowLeft, List, X } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Tooltip } from "@/components/ui/tooltip";
import { AccountBlock, NavList, Wordmark } from "./nav";

/** Fixed left sidebar at >= 1024 px (DESIGN 12.1). */
export function Sidebar({ name, needsApproval }: { name: string; needsApproval: number | null }) {
  return (
    <aside className="sticky top-app hidden h-app w-sidebar shrink-0 flex-col border-line border-r bg-canvas px-3 py-4 lg:flex">
      <div className="px-3 pb-6">
        <Wordmark />
      </div>
      <nav aria-label="Main" className="flex-1">
        <NavList initialNeedsApproval={needsApproval} />
      </nav>
      <AccountBlock name={name} />
    </aside>
  );
}

/** Sticky top bar with a menu drawer below 1024 px (DESIGN 12.1). */
export function TopBar({ name, needsApproval }: { name: string; needsApproval: number | null }) {
  const [open, setOpen] = useState(false);
  const drawer = useRef<HTMLDialogElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const pathname = usePathname();

  useEffect(() => {
    const dialog = drawer.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Navigating closes the drawer.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs on route change only
  useEffect(() => setOpen(false), [pathname]);

  return (
    <header className="sticky top-app z-(--z-topbar) flex h-topbar items-center gap-2 border-line border-b bg-surface px-2 lg:hidden">
      <button
        ref={menuButton}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(true)}
        className="color-motion inline-flex h-control items-center gap-2 rounded-md px-2 text-body text-fg-secondary hover:bg-surface-hover pointer-coarse:min-h-touch"
      >
        <List size={20} aria-hidden="true" />
        Menu
      </button>
      <Wordmark />
      <Suspense fallback={null}>
        <TopBarBackLink />
      </Suspense>
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: a scrim click; the keyboard closes the drawer with Esc (onCancel) */}
      <dialog
        ref={drawer}
        aria-label="Menu"
        onCancel={(event) => {
          event.preventDefault();
          setOpen(false);
        }}
        onClick={(event) => {
          if (event.target === drawer.current) setOpen(false);
        }}
        onClose={() => menuButton.current?.focus()}
        className="drawer-motion drawer-size m-0 bg-canvas p-0 shadow-dialog open:flex open:flex-col"
      >
        <div className="flex h-topbar items-center justify-between border-line border-b px-4">
          <Wordmark />
          <Tooltip content="Close menu" side="bottom">
            <button
              type="button"
              aria-label="Close menu"
              onClick={() => setOpen(false)}
              className="color-motion inline-flex size-control items-center justify-center rounded-md text-icon hover:bg-surface-hover-canvas pointer-coarse:size-touch"
            >
              <X size={20} aria-hidden="true" />
            </button>
          </Tooltip>
        </div>
        <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 py-4">
          <NavList initialNeedsApproval={needsApproval} onNavigate={() => setOpen(false)} />
        </nav>
        <div className="px-3 pb-4">
          <AccountBlock name={name} />
        </div>
      </dialog>
    </header>
  );
}

/** On ticket pages, "Inbox" back to the queue with the same filters. */
function TopBarBackLink() {
  const pathname = usePathname();
  const params = useSearchParams();
  if (!pathname.startsWith("/tickets/")) return null;
  const query = params.toString();
  return (
    <Link
      href={`/inbox${query ? `?${query}` : ""}`}
      className="color-motion ml-auto inline-flex h-control items-center gap-1.5 rounded-md px-2 text-body text-fg-accent hover:bg-surface-hover pointer-coarse:min-h-touch"
    >
      <ArrowLeft size={16} aria-hidden="true" />
      Inbox
    </Link>
  );
}

export function SkipLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      className="sr-only rounded-md bg-surface px-3 py-2 font-medium text-body text-fg-accent shadow-popover focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-(--z-skiplink)"
    >
      {children}
    </a>
  );
}
