"use client";

import { type ReactElement, type ReactNode, useEffect, useId, useRef, useState } from "react";

/**
 * Tooltip for icon-only buttons, truncated text and shortcut hints (DESIGN 14.13): after
 * 400 ms on hover, at once on keyboard focus, Esc hides it. Never interactive, never the
 * only place information lives (the trigger has the same text as its accessible name).
 * A `shortcut` is mentioned only at >= 1280 px with a fine pointer (DESIGN 22.4, D-35).
 */
export function Tooltip({
  content,
  shortcut,
  children,
  side = "top",
}: {
  content: ReactNode;
  shortcut?: string;
  children: ReactElement;
  side?: "top" | "bottom";
}) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );

  function clear() {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  }

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: hover and focus only drive the visual tooltip; the trigger inside is the interactive element
    <span
      className="relative inline-flex"
      onPointerEnter={(event) => {
        if (event.pointerType !== "mouse") return;
        clear();
        timer.current = window.setTimeout(() => setOpen(true), 400);
      }}
      onPointerLeave={() => {
        clear();
        setOpen(false);
      }}
      onFocus={(event) => {
        if ((event.target as HTMLElement).matches(":focus-visible")) setOpen(true);
      }}
      onBlur={() => setOpen(false)}
    >
      {children}
      {open ? (
        <span
          id={id}
          role="tooltip"
          className={`pointer-events-none absolute left-1/2 z-(--z-tooltip) w-max max-w-(--size-tooltip) -translate-x-1/2 rounded-sm bg-surface-inverse px-2 py-1 text-caption text-fg-inverse shadow-popover ${
            side === "top" ? "bottom-full mb-1.5" : "top-full mt-1.5"
          }`}
        >
          {content}
          {shortcut ? <span className="hidden keys:inline"> ({shortcut})</span> : null}
        </span>
      ) : null}
    </span>
  );
}
