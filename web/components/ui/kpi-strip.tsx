import type { ReactNode } from "react";
import { cn } from "./cn";

export type Kpi = { label: string; value: ReactNode | null; context?: ReactNode; testId?: string };

/**
 * KPI strip (DESIGN 14.9): one bordered panel divided by hairlines, not separate cards.
 * A null value reads "No data", never 0 or 0%.
 */
export function KpiStrip({
  title,
  items,
  className,
}: {
  title: string;
  items: Kpi[];
  className?: string;
}) {
  return (
    <section
      aria-label={title}
      className={cn("overflow-hidden rounded-lg border border-line bg-surface", className)}
    >
      <h2 className="sr-only">{title}</h2>
      <dl className="grid grid-cols-2 gap-px bg-line md:grid-cols-3 xl:grid-cols-4">
        {items.map((item) => (
          <div
            key={item.label}
            data-testid={item.testId}
            className="min-w-0 space-y-1 bg-surface px-4 py-3"
          >
            <dt className="text-small text-fg-secondary">{item.label}</dt>
            <dd className="tabular text-fg text-metric">
              {item.value === null ? (
                <span className="text-body text-fg-tertiary">No data</span>
              ) : (
                item.value
              )}
            </dd>
            {item.context ? <dd className="text-small text-fg-tertiary">{item.context}</dd> : null}
          </div>
        ))}
      </dl>
    </section>
  );
}
