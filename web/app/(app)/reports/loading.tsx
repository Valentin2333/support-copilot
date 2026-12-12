import { PageShell } from "@/components/ui/page";
import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";

export default function ReportsLoading() {
  return (
    <PageShell>
      <SkeletonRegion label="Loading reports" className="space-y-8">
        <div className="space-y-2">
          <SkeletonBlock className="h-6 w-1/4" />
          <SkeletonBlock className="h-4 w-1/2" />
        </div>
        <div className="divide-y divide-line rounded-lg border border-line bg-surface">
          {["a", "b", "c", "d", "e", "f"].map((key) => (
            <div key={key} className="flex h-row items-center gap-6 px-3">
              <SkeletonBlock className="h-4 w-1/4" />
              <SkeletonBlock className="h-4 w-1/6" />
              <SkeletonBlock className="h-4 w-1/4" />
            </div>
          ))}
        </div>
      </SkeletonRegion>
    </PageShell>
  );
}
