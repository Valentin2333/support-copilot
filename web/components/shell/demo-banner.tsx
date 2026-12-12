"use client";

import { useEffect, useRef } from "react";

/**
 * Demo banner (DESIGN 12.1, D-28, D-48): only with DEMO_MODE=true. At least 32 px high; when the
 * text wraps it grows, and `--banner-height` on the shell follows its real height so the
 * full-height panes (`h-app`) and sticky bars (`top-app`) stay below it.
 */
export function DemoBanner() {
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
      <p className="md:hidden">Public demo with sample data.</p>
      <p className="hidden md:block">
        Public demo with sample data. Anyone with the demo password, shown on the sign-in page, can
        make changes.
      </p>
    </section>
  );
}
