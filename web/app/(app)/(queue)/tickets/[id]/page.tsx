import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { LoadError } from "@/components/states/load-error";
import { TicketWorkspace } from "@/components/ticket/ticket-workspace";
import { orderSnapshot } from "@/lib/schemas";
import { autoApproveThreshold, getTicket, readDashboardConfig } from "@/lib/server/data";
import { requireSession } from "@/lib/server/session";
import TicketNotFound from "./not-found";

type Props = { params: Promise<{ id: string }> };

const UUID_SHAPE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  await requireSession();
  const { id } = await params;
  if (!UUID_SHAPE.test(id)) return { title: "Ticket not found" };
  const result = await getTicket(id);
  // D-30: the not-found content renders in place (HTTP 200), so the title must say so.
  if (!result.ok)
    return { title: result.error.kind === "not_found" ? "Ticket not found" : "Ticket" };
  return { title: `${result.data.subject || "(no subject)"} · Ticket` };
}

/** One ticket (DESIGN 21.3). Read on the server through the BFF; decided in the browser. */
export default async function TicketPage({ params }: Props) {
  await requireSession();
  const { id } = await params;
  if (!UUID_SHAPE.test(id)) notFound();
  const [result, config] = await Promise.all([getTicket(id), readDashboardConfig()]);
  if (!result.ok) {
    // Rendered in place rather than with notFound(): once the loading boundary has
    // streamed, notFound() after an awaited fetch left the response hanging (Next 16.5 dev).
    if (result.error.kind === "not_found") return <TicketNotFound />;
    return (
      <div className="px-4 py-6 md:px-6 xl:px-8">
        <h1 className="sr-only">Ticket</h1>
        <LoadError kind={result.error.kind} className="max-w-reading" />
      </div>
    );
  }
  const ticket = result.data;
  const parsedOrder = ticket.order_snapshot ? orderSnapshot.safeParse(ticket.order_snapshot) : null;
  return (
    <TicketWorkspace
      key={ticket.id}
      ticket={ticket}
      order={parsedOrder?.success ? parsedOrder.data : null}
      snapshotPresent={ticket.order_snapshot !== null}
      threshold={autoApproveThreshold(config)}
      demoMode={config?.demo_mode ?? false}
      budget={config?.llm_budget ?? null}
    />
  );
}
