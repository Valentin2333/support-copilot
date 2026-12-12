import { cn } from "./cn";

/** A static block shaped like the content it replaces (DESIGN 14.16). */
export function SkeletonBlock({ className }: { className?: string }) {
  return <span aria-hidden="true" className={cn("skeleton-block block", className)} />;
}

/**
 * A loading region: aria-busy, one visually hidden label, and blocks that appear after
 * 200 ms so near-instant loads do not flash. `className` lays out the blocks themselves
 * (spacing between them), so skeletons keep the real layout's rhythm (DESIGN 14.16).
 */
export function SkeletonRegion({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div aria-busy="true" className="relative">
      <span className="sr-only" role="status">
        {label}
      </span>
      <div className={cn("skeleton-region", className)}>{children}</div>
    </div>
  );
}
