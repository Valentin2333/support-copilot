import { PageShell } from "@/components/ui/page";
import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";

export default function ReportLoading() {
  return (
    <PageShell>
      <SkeletonRegion label="Loading report" className="space-y-8">
        <div className="space-y-2">
          <SkeletonBlock className="h-4 w-1/6" />
          <SkeletonBlock className="h-6 w-1/4" />
          <SkeletonBlock className="h-4 w-1/3" />
        </div>
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-4">
          {["a", "b", "c", "d", "e", "f"].map((key) => (
            <div key={key} className="space-y-2 bg-surface px-4 py-3">
              <SkeletonBlock className="h-4 w-1/2" />
              <SkeletonBlock className="h-8 w-1/3" />
            </div>
          ))}
        </div>
        <div className="space-y-3 rounded-lg border border-line bg-surface p-4">
          <SkeletonBlock className="h-5 w-1/4" />
          <SkeletonBlock className="h-(--size-chart) w-full" />
        </div>
      </SkeletonRegion>
    </PageShell>
  );
}
