import { type ReactNode, Suspense } from "react";
import { QueueProvider } from "@/components/queue/queue-context";
import { QueueFrame } from "@/components/queue/queue-frame";

/** /inbox and /tickets/[id] share the queue (DESIGN 5, route groups). */
export default function QueueLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={null}>
      <QueueProvider>
        <QueueFrame>{children}</QueueFrame>
      </QueueProvider>
    </Suspense>
  );
}
