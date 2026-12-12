import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";

/** Ticket skeleton shaped like the header, slip and email (DESIGN 20.1). */
export default function TicketLoading() {
  return (
    <SkeletonRegion
      label="Loading the ticket"
      className="mx-auto max-w-reading space-y-6 px-4 py-6 md:px-6 xl:px-8"
    >
      <div className="space-y-3">
        <SkeletonBlock className="h-6 w-2/3" />
        <SkeletonBlock className="h-4 w-1/2" />
        <SkeletonBlock className="h-5 w-1/4" />
      </div>
      <SkeletonBlock className="h-16 w-full rounded-lg" />
      <div className="space-y-2">
        <SkeletonBlock className="h-5 w-1/3" />
        <SkeletonBlock className="h-16 w-full rounded-md" />
      </div>
    </SkeletonRegion>
  );
}
