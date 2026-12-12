import type { Metadata } from "next";
import { Kbd } from "@/components/ui/kbd";
import { getTicketCounts } from "@/lib/server/data";
import { requireSession } from "@/lib/server/session";

export async function generateMetadata(): Promise<Metadata> {
  await requireSession();
  const counts = await getTicketCounts();
  const waiting = counts.ok ? (counts.data.by_status.awaiting_approval ?? 0) : null;
  return { title: waiting ? `Inbox (${waiting} need approval)` : "Inbox" };
}

/** The detail placeholder beside the queue at >= 1280 px (DESIGN 12.2). */
export default async function InboxPage() {
  await requireSession();
  return (
    <div className="flex h-full min-h-64 flex-col items-center justify-center gap-2 px-8 text-center">
      <p className="max-w-sm text-body text-fg-tertiary">
        Select a ticket to see the email, the AI draft and its evidence.
      </p>
      <p className="hidden text-small text-fg-tertiary keys:block">
        <Kbd>j</Kbd> / <Kbd>k</Kbd> to move through the queue
      </p>
    </div>
  );
}
