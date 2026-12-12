"use client";

import { Warning } from "@phosphor-icons/react/ssr";
import { useEffect, useRef } from "react";
import { cn } from "@/components/ui/cn";
import type { BannerCopy } from "@/lib/demo-copy";

/**
 * Demo banner (DESIGN 12.1, D-28, D-49): only with DEMO_MODE=true; its copy comes from what the
 * API confirms (lib/demo-copy.ts `bannerCopy`). At least 32 px high; when the
 * text wraps it grows, and `--banner-height` on the shell follows its real height so the
 * full-height panes (`h-app`) and sticky bars (`top-app`) stay below it.
 */
export function DemoBanner({ copy }: { copy: BannerCopy }) {
  const ref = useRef<HTMLElement>(null);
  const warning = copy.tone === "attention";

  useEffect(() => {
    const banner = ref.current;
    const shell = banner?.parentElement;
    if (!banner || !shell) return;
    const observer = new ResizeObserver(() => {
      shell.style.setProperty("--banner-height", `${banner.getBoundingClientRect().height}px`);
    });
    observer.observe(banner);
    return () => observer.disconnect();
  }, []);

  return (
    <section
      ref={ref}
      aria-label="Demo"
      data-testid="demo-banner"
      data-tone={copy.tone}
      className={cn(
        "sticky top-0 z-(--z-topbar) flex min-h-8 items-center justify-center gap-2 border-b px-4 py-1.5 text-center text-small",
        warning
          ? "border-attention-line bg-attention-bg text-attention-fg"
          : "border-line bg-neutral-bg text-fg-secondary",
      )}
    >
      {warning ? (
        <Warning size={16} aria-hidden="true" className="shrink-0 text-attention-icon" />
      ) : null}
      <p className="md:hidden">{copy.short}</p>
      <p className="hidden md:block">{copy.full}</p>
    </section>
  );
}
