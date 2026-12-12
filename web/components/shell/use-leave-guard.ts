"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";

/**
 * Warns before unsaved text is lost (DESIGN 15.3): `beforeunload` for closing the tab, and
 * for in-app links a call to `onBlocked(proceed)` so the page can show its confirm dialog.
 */
export function useLeaveGuard(dirty: boolean, onBlocked: (proceed: () => void) => void) {
  const router = useRouter();
  const blocked = useRef(onBlocked);
  blocked.current = onBlocked;

  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    const onClick = (event: MouseEvent) => {
      const link = (event.target as HTMLElement | null)?.closest("a[href]");
      if (!link || event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const href = link.getAttribute("href") ?? "";
      if (
        !href.startsWith("/") ||
        href.startsWith("//") ||
        link.getAttribute("target") === "_blank"
      )
        return;
      event.preventDefault();
      event.stopPropagation();
      blocked.current(() => router.push(href));
    };
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty, router]);
}
