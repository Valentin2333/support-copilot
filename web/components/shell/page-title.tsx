"use client";

import { type ReactNode, useEffect, useRef } from "react";
import { consumeFocusIntent } from "./focus-intent";

/**
 * A page's h1. After client navigation it takes focus (tabindex -1), so keyboard and screen
 * reader users start at the new content; not on the first page load.
 */
export function PageTitle({
  children,
  className,
  id,
}: {
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (consumeFocusIntent()) ref.current?.focus({ preventScroll: false });
  }, []);
  return (
    <h1 ref={ref} id={id} tabIndex={-1} className={className}>
      {children}
    </h1>
  );
}
