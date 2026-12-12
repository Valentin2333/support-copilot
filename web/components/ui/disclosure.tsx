"use client";

import { CaretRight } from "@phosphor-icons/react/ssr";
import { type ReactNode, useId, useState } from "react";
import { cn } from "./cn";

/**
 * A collapsible section (DESIGN 14.10): a button with aria-expanded and aria-controls and a
 * caret that rotates. Opens without animating height.
 */
export function Disclosure({
  summary,
  children,
  defaultOpen = false,
  headingLevel,
  className,
  buttonClassName,
  meta,
}: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  /** Wrap the button in a heading of this level (for sections), or none (inline toggles). */
  headingLevel?: 2 | 3;
  className?: string;
  buttonClassName?: string;
  meta?: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panelId = useId();
  const button = (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={panelId}
      onClick={() => setOpen((value) => !value)}
      className={cn(
        "color-motion -mx-1 inline-flex min-h-6 items-center gap-1.5 rounded-sm px-1 text-left hover:bg-surface-hover pointer-coarse:min-h-touch",
        buttonClassName,
      )}
    >
      <CaretRight
        size={16}
        aria-hidden="true"
        className={cn("caret-motion shrink-0 text-icon", open && "rotate-90")}
      />
      <span>{summary}</span>
    </button>
  );
  const Heading = headingLevel === 3 ? "h3" : "h2";
  return (
    <div className={className}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        {headingLevel ? <Heading className="font-semibold text-heading">{button}</Heading> : button}
        {meta ? <span className="text-small text-fg-tertiary">{meta}</span> : null}
      </div>
      <div id={panelId} hidden={!open} className="pt-3">
        {children}
      </div>
    </div>
  );
}
