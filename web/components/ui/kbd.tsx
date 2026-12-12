import type { ReactNode } from "react";
import { cn } from "./cn";

/** Key cap (DESIGN 14.5). Hidden from assistive tech: the shortcut is in aria-keyshortcuts. */
export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span aria-hidden="true" className="contents">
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
