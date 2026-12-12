"use client";

import { useEffect, useRef } from "react";
import type { BannerCopy } from "@/lib/demo-copy";

/**
 * Demo banner (DESIGN 12.1, D-28, D-49): only with DEMO_MODE=true; its copy comes from what the
 * API confirms (lib/demo-copy.ts `bannerCopy`). At least 32 px high; when the
 * text wraps it grows, and `--banner-height` on the shell follows its real height so the
 * full-height panes (`h-app`) and sticky bars (`top-app`) stay below it.
 */
export function DemoBanner({ copy }: { copy: BannerCopy }) {
  const ref = useRef<HTMLElement>(null);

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
      className="sticky top-0 z-(--z-topbar) flex min-h-8 items-center justify-center border-line border-b bg-neutral-bg px-4 py-1.5 text-center text-small text-fg-secondary"
    >
      <p className="md:hidden">{copy.short}</p>
      <p className="hidden md:block">{copy.full}</p>
    </section>
  );
}
