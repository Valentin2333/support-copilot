"use client";

import { useSyncExternalStore } from "react";
import { formatDateTime } from "@/lib/format";

const noop = () => () => {};

/**
 * An absolute time in the reader's time zone ("12 Dec 2026, 14:05 CET"). The server renders
 * UTC; the browser swaps in local time after hydration, without a mismatch.
 */
export function LocalTime({ iso, className }: { iso: string; className?: string }) {
  const onClient = useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
  return (
    <time dateTime={iso} className={className}>
      {formatDateTime(iso, onClient ? undefined : "UTC")}
    </time>
  );
}
