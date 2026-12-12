import type { ReactNode } from "react";
import { PageTitle } from "@/components/shell/page-title";
import { ButtonLink } from "./button";
import { cn } from "./cn";

/**
 * A single scrolling page on canvas (DESIGN 12.4): content up to --container-page, gutters
 * of 16 / 24 / 32 px, 32 px between major sections.
 */
export function PageShell({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "mx-auto w-full max-w-page space-y-8 px-4 py-6 md:px-6 xl:px-8 xl:py-8",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** h1 (text-page), one line of context, and page-level controls that wrap below 768 px. */
export function PageHeader({
  title,
  context,
  actions,
  before,
  after,
}: {
  title: ReactNode;
  context?: ReactNode;
  actions?: ReactNode;
  /** Above the title, e.g. a back link. */
  before?: ReactNode;
  /** Under the context line, e.g. a state badge with its explanation. */
  after?: ReactNode;
}) {
  return (
    <header className="space-y-3">
      {before}
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0 space-y-1">
          <PageTitle className="text-page text-fg">{title}</PageTitle>
          {context ? <p className="text-small text-fg-tertiary">{context}</p> : null}
        </div>
        {actions ? (
          <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>
        ) : null}
      </div>
      {after}
    </header>
  );
}

/** Empty state (DESIGN 20.2): what is empty, why, and at most one action. No illustrations. */
export function EmptyState({
  children,
  action,
  className,
  testId,
}: {
  children: ReactNode;
  action?: { href: string; label: string };
  className?: string;
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      className={cn(
        "space-y-3 rounded-lg border border-line bg-surface px-4 py-8 text-center",
        className,
      )}
    >
      <p className="mx-auto max-w-reading text-body text-fg-secondary">{children}</p>
      {action ? (
        <ButtonLink href={action.href} variant="secondary" size="md">
          {action.label}
        </ButtonLink>
      ) : null}
    </div>
  );
}
