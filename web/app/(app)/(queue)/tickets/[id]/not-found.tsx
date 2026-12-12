import { TicketNotFoundView } from "@/components/ticket/ticket-not-found";
import { demoFacts, notFoundResetSentence } from "@/lib/demo-copy";
import { readDashboardConfig } from "@/lib/server/data";

/**
 * DESIGN 20.3, D-30 and D-49. Also rendered in place by the ticket page when the API answers 404.
 * The reset sentence appears only when the API reports demo mode and its reset time.
 */
export default async function TicketNotFound() {
  const config = await readDashboardConfig();
  return <TicketNotFoundView resetSentence={notFoundResetSentence(demoFacts(config))} />;
}
