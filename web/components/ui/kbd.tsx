import type { ReactNode } from "react";
import { cn } from "./cn";

/**
 * Key cap (DESIGN 14.5). Hidden from assistive tech: the shortcut is in aria-keyshortcuts.
 * As a hint it shows only at >= 1280 px with a fine pointer (D-35); `always` is for the
 * shortcuts list itself.
 */
export function Kbd({
  children,
  className,
  always = false,
}: {
  children: ReactNode;
  className?: string;
  always?: boolean;
}) {
  return (
    <span aria-hidden="true" className={always ? "contents" : "hidden keys:contents"}>
      <kbd
        className={cn(
          "inline-flex min-w-5 items-center justify-center rounded-xs border border-line-strong bg-neutral-bg px-1 font-mono font-normal text-caption text-fg-secondary",
          className,
        )}
      >
        {children}
      </kbd>
    </span>
  );
}
