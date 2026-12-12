import type { ReactNode } from "react";
import type { StateIconName, Tone } from "@/lib/labels";
import { cn } from "./cn";
import { StateIcon } from "./state-icon";
import { TONE_CLASSES } from "./tone";

/**
 * Status badge (DESIGN 14.1): icon and text, always both; never wraps; not interactive.
 * The 1 px border keeps the shape in forced-colors mode.
 */
export function Badge({
  tone,
  icon,
  children,
  title,
  className,
}: {
  tone: Tone;
  icon?: StateIconName | null;
  children: ReactNode;
  title?: string;
  className?: string;
}) {
  const t = TONE_CLASSES[tone];
  return (
    <span
      title={title}
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-sm border px-1.5 py-0.5 font-medium text-caption",
        t.bg,
        t.fg,
        t.line,
        className,
      )}
    >
      {icon ? <StateIcon name={icon} size={14} className={t.icon} /> : null}
      {children}
    </span>
  );
}

/** Neutral label for category, source and small facts (DESIGN 14.2). */
export function Tag({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center whitespace-nowrap rounded-sm border border-line px-1.5 text-caption text-fg-secondary",
        className,
      )}
    >
      {children}
    </span>
  );
}

/** Compact approval-reason group for queue rows and headers (DESIGN 14.3). */
export function RiskTag({ kind }: { kind: "money" | "security" }) {
  return kind === "money" ? (
    <Badge tone="money" icon="CurrencyCircleDollar">
      Money
    </Badge>
  ) : (
    <Badge tone="danger" icon="ShieldWarning">
      Security
    </Badge>
  );
}
