import { PageShell } from "@/components/ui/page";
import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";

function StripSkeleton({ cells }: { cells: number }) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="-mt-px -ml-px grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4">
        {Array.from({ length: cells }, (_, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: static placeholders
          <div key={index} className="space-y-2 border-line border-t border-l px-4 py-3">
            <SkeletonBlock className="h-4 w-1/2" />
            <SkeletonBlock className="h-8 w-1/3" />
            <SkeletonBlock className="h-4 w-2/3" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Skeleton of the stats page: header, two KPI strips and four chart panels (DESIGN 20.1). */
export default function StatsLoading() {
  return (
    <PageShell>
      <SkeletonRegion label="Loading stats" className="space-y-8">
        <div className="space-y-2">
          <SkeletonBlock className="h-6 w-1/6" />
          <SkeletonBlock className="h-4 w-1/3" />
        </div>
        <div className="space-y-3">
          <StripSkeleton cells={7} />
          <StripSkeleton cells={5} />
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
          {Array.from({ length: 4 }, (_, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: static placeholders
            <div key={index} className="space-y-3 rounded-lg border border-line bg-surface p-4">
              <SkeletonBlock className="h-5 w-1/3" />
              <SkeletonBlock className="h-4 w-2/3" />
              <div className="flex h-(--size-chart) items-end gap-2">
                {["h-2/5", "h-3/5", "h-1/3", "h-4/5", "h-1/2", "h-2/3", "h-1/4"].map((height) => (
                  <SkeletonBlock key={height} className={`w-full ${height}`} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </SkeletonRegion>
    </PageShell>
  );
}
