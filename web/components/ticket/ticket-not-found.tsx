import { ArrowLeft } from "@phosphor-icons/react/ssr";
import { PageTitle } from "@/components/shell/page-title";
import { ButtonLink } from "@/components/ui/button";

/**
 * Ticket not found (DESIGN 20.3, D-30, D-48, D-49). It carries the page's h1: after client
 * navigation focus lands on it (DESIGN 22.2). `resetSentence` only when the API reports demo
 * mode and its reset time.
 */
export function TicketNotFoundView({ resetSentence }: { resetSentence: string | null }) {
  return (
    <div
      className="max-w-reading space-y-3 px-4 py-10 md:px-6 xl:px-8"
      data-testid="ticket-not-found"
    >
      <PageTitle className="text-title">Ticket not found</PageTitle>
      <p className="text-body text-fg-secondary">
        There is no ticket with this id. Check the link, or go back to the inbox.
        {resetSentence ? ` ${resetSentence}` : null}
      </p>
      <ButtonLink href="/inbox" icon={<ArrowLeft size={16} aria-hidden="true" />}>
        Back to inbox
      </ButtonLink>
    </div>
  );
}
