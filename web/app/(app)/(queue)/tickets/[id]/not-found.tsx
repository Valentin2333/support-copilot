import { ArrowLeft } from "@phosphor-icons/react/ssr";
import { PageTitle } from "@/components/shell/page-title";
import { ButtonLink } from "@/components/ui/button";

/**
 * DESIGN 20.3 and D-30. Also rendered in place by the ticket page when the API answers 404,
 * so it carries the page's h1: after client navigation focus lands on it (DESIGN 22.2).
 */
export default function TicketNotFound() {
  return (
    <div
      className="max-w-reading space-y-3 px-4 py-10 md:px-6 xl:px-8"
      data-testid="ticket-not-found"
    >
      <PageTitle className="text-title">Ticket not found</PageTitle>
      <p className="text-body text-fg-secondary">
        There is no ticket with this id. It may have been removed by the daily demo reset.
      </p>
      <ButtonLink href="/inbox" icon={<ArrowLeft size={16} aria-hidden="true" />}>
        Back to inbox
      </ButtonLink>
    </div>
  );
}
