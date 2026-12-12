import type { ReactNode } from "react";
import type { StateIconName, Tone } from "@/lib/labels";
import { cn } from "./cn";
import { StateIcon } from "./state-icon";
import { TONE_CLASSES } from "./tone";

const DEFAULT_ICON: Record<Tone, StateIconName> = {
  info: "Info",
  neutral: "Info",
  attention: "Warning",
  money: "CurrencyCircleDollar",
  danger: "WarningOctagon",
  success: "CheckCircle",
};

/**
 * Inline banner (DESIGN 14.14): tinted, with a 4 px left rule in the tone's icon color.
 * `role="alert"` only for errors that block the current task (pass `alert`).
 */
export function Notice({
  tone,
  title,
  children,
  action,
  icon,
  alert = false,
  className,
  id,
  headingLevel = 2,
  tabIndex,
  compact = false,
}: {
  tone: Tone;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  icon?: StateIconName;
  alert?: boolean;
  className?: string;
  id?: string;
  headingLevel?: 2 | 3 | null;
  tabIndex?: number;
  /** One-line status in a narrow column (14.14 compact, D-45): no title, small text. */
  compact?: boolean;
}) {
  const t = TONE_CLASSES[tone];
  if (compact) {
    return (
      <div
        id={id}
        tabIndex={tabIndex}
        role={alert ? "alert" : undefined}
        className={cn(
          "flex items-start gap-2 rounded-md border px-3 py-1.5 text-small text-fg-secondary",
          t.bg,
          t.line,
          className,
        )}
      >
        {/* Icon box is one line high, so the icon centres on the first line of text. */}
        <span className="flex h-(--text-small--line-height) shrink-0 items-center">
          <StateIcon name={icon ?? DEFAULT_ICON[tone]} size={16} className={t.icon} />
        </span>
        <p className="min-w-0 flex-1 wrap-anywhere">{children}</p>
      </div>
    );
  }
  const Heading = headingLevel === 3 ? "h3" : headingLevel === 2 ? "h2" : "p";
  return (
    <div
      id={id}
      tabIndex={tabIndex}
      role={alert ? "alert" : undefined}
      className={cn(
        "flex gap-3 rounded-lg border border-l-4 px-4 py-3",
        t.bg,
        t.line,
        t.rule,
        className,
      )}
    >
      <StateIcon name={icon ?? DEFAULT_ICON[tone]} size={20} className={cn("shrink-0", t.icon)} />
      <div className="min-w-0 flex-1 space-y-1">
        {title ? <Heading className="font-semibold text-body text-fg">{title}</Heading> : null}
        {children ? (
          <div className="text-body text-fg-secondary wrap-anywhere">{children}</div>
        ) : null}
        {action ? <div className="flex flex-wrap items-center gap-2 pt-1">{action}</div> : null}
      </div>
    </div>
  );
}
