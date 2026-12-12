import type { CSSProperties, ReactNode } from "react";
import { Sidebar, SkipLink, TopBar } from "@/components/shell/app-chrome";
import { DemoBanner } from "@/components/shell/demo-banner";
import { ShortcutsProvider } from "@/components/shell/shortcuts";
import { StatusRegionProvider } from "@/components/shell/status-region";
import { ToastProvider } from "@/components/shell/toasts";
import { bannerCopy, demoFacts } from "@/lib/demo-copy";
import { getTicketCounts, readDashboardConfig } from "@/lib/server/data";
import { webDemoFlag } from "@/lib/server/env";
import { requireSession } from "@/lib/server/session";

/** The signed-in shell (DESIGN 12.1): skip link, sidebar or top bar, one status region. */
export default async function AppLayout({ children }: { children: ReactNode }) {
  const session = await requireSession();
  const demo = webDemoFlag();
  const [counts, config] = await Promise.all([
    getTicketCounts(),
    demo ? readDashboardConfig() : Promise.resolve(null),
  ]);
  const needsApproval = counts.ok ? (counts.data.by_status.awaiting_approval ?? 0) : null;

  return (
    <StatusRegionProvider>
      <ToastProvider>
        <ShortcutsProvider>
          <div
            style={
              demo
                ? // 32 px until the banner measures itself (it grows when its text wraps).
                  ({ "--banner-height": "calc(var(--spacing) * 8)" } as CSSProperties)
                : undefined
            }
          >
            <SkipLink href="#main">Skip to main content</SkipLink>
            {demo ? <DemoBanner copy={bannerCopy(demoFacts(config))} /> : null}
            <div className="lg:flex">
              <Sidebar name={session.name} needsApproval={needsApproval} />
              <TopBar name={session.name} needsApproval={needsApproval} />
              <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">
                {children}
              </main>
            </div>
          </div>
        </ShortcutsProvider>
      </ToastProvider>
    </StatusRegionProvider>
  );
}
