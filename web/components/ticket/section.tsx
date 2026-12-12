import { type ReactNode, useId } from "react";
import { Tag } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";

/** A ticket section: an h2 in `text-heading`, optional tag and actions (DESIGN 14.10). */
export function Section({
  title,
  tag,
  actions,
  children,
  className,
  testId,
}: {
  title: ReactNode;
  tag?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  testId?: string;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className={cn("min-w-0 space-y-3", className)}
      data-testid={testId}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 id={id} className="text-heading">
            {title}
          </h2>
          {tag ? <Tag>{tag}</Tag> : null}
        </div>
        {actions ? <div className="flex items-center gap-1">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}
