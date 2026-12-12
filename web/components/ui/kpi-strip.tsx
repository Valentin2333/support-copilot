import type { ReactNode } from "react";
import { cn } from "./cn";

export type Kpi = { label: string; value: ReactNode | null; context?: ReactNode; testId?: string };

/**
 * KPI strip (DESIGN 14.9): one bordered panel divided by hairlines, not separate cards.
 * Each cell draws its own top and left hairline and the grid is pulled up and left by 1 px
 * under the panel's clipped border, so a short last row leaves plain surface, not grey
 * filler. A null value reads "No data", never 0 or 0%.
 */
export function KpiStrip({
  title,
  items,
  className,
  standalone = true,
}: {
  title: string;
  items: Kpi[];
  className?: string;
  /** False when the strip sits inside a section that already carries the heading, so the
   * page never has two landmarks with the same name. */
  standalone?: boolean;
}) {
  const Wrapper = standalone ? "section" : "div";
  return (
    <Wrapper
      aria-label={standalone ? title : undefined}
      className={cn("overflow-hidden rounded-lg border border-line bg-surface", className)}
    >
      {standalone ? <h2 className="sr-only">{title}</h2> : null}
      <dl className="-mt-px -ml-px grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4">
        {items.map((item) => (
          <div
            key={item.label}
            data-testid={item.testId}
            className="min-w-0 space-y-1 border-line border-t border-l px-4 py-3"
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
    </Wrapper>
  );
}
