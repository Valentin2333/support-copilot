import { ArrowLeft } from "@phosphor-icons/react/ssr";
import { ButtonLink } from "@/components/ui/button";

export default function TicketNotFound() {
  return (
    <div className="max-w-reading space-y-3 px-4 py-10 md:px-6 xl:px-8">
      <h1 className="text-title">Ticket not found</h1>
      <p className="text-body text-fg-secondary">
        There is no ticket with this id. It may have been removed by the daily demo reset.
      </p>
      <ButtonLink href="/inbox" icon={<ArrowLeft size={16} aria-hidden="true" />}>
        Back to inbox
      </ButtonLink>
    </div>
  );
}
