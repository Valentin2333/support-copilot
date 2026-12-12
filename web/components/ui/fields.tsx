import { CaretDown, WarningCircle } from "@phosphor-icons/react/ssr";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "./cn";

/**
 * Form controls (DESIGN 15.3): label above, helper and error linked with aria-describedby,
 * 32 px on fine pointers, 44 px on coarse ones, 16 px text below 768 px (no iOS zoom).
 */
export const controlClasses = cn(
  "color-motion block w-full min-w-0 rounded-md border border-line-control bg-surface px-3 text-prose text-fg md:text-body",
  "placeholder:text-fg-tertiary hover:border-fg-tertiary",
  "aria-invalid:border-danger-icon disabled:border-line disabled:text-fg-disabled",
  "pointer-coarse:min-h-touch",
);

export function Label({
  htmlFor,
  children,
  optional = false,
  className,
}: {
  htmlFor: string;
  children: ReactNode;
  optional?: boolean;
  className?: string;
}) {
  return (
    <label htmlFor={htmlFor} className={cn("block font-medium text-body text-fg", className)}>
      {children}
      {optional ? <span className="font-normal text-fg-secondary"> (optional)</span> : null}
    </label>
  );
}

export function Helper({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} className="text-small text-fg-secondary">
      {children}
    </p>
  );
}

export function FieldError({ id, children }: { id: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <p id={id} className="flex items-start gap-1.5 text-body text-danger-fg">
      <WarningCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-danger-icon" />
      <span>{children}</span>
    </p>
  );
}

type FieldShellProps = {
  id: string;
  label: ReactNode;
  helper?: ReactNode;
  error?: string | null;
  optional?: boolean;
  children: (describedBy: string | undefined) => ReactNode;
  trailingLabel?: ReactNode;
  className?: string;
};

/** Label, helper, control and error in the DESIGN 15.3 order, with ids wired up. */
export function Field({
  id,
  label,
  helper,
  error,
  optional,
  children,
  trailingLabel,
  className,
}: FieldShellProps) {
  const helperId = helper ? `${id}-helper` : null;
  const errorId = error ? `${id}-error` : null;
  const describedBy = [errorId, helperId].filter(Boolean).join(" ") || undefined;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className="flex items-baseline justify-between gap-3">
        <Label htmlFor={id} optional={optional}>
          {label}
        </Label>
        {trailingLabel}
      </div>
      {helper && helperId ? <Helper id={helperId}>{helper}</Helper> : null}
      {children(describedBy)}
      {errorId ? <FieldError id={errorId}>{error}</FieldError> : null}
    </div>
  );
}

export function TextInput({
  className,
  inputSize = "md",
  ...rest
}: ComponentProps<"input"> & { inputSize?: "md" | "lg" }) {
  return (
    <input
      {...rest}
      className={cn(controlClasses, inputSize === "lg" ? "h-control-lg" : "h-control", className)}
    />
  );
}

export function TextArea({ className, ...rest }: ComponentProps<"textarea">) {
  return (
    <textarea
      {...rest}
      className={cn(controlClasses, "resize-y py-2 text-prose md:text-prose", className)}
    />
  );
}

/**
 * Native select with the browser's arrow replaced by our caret. Chromium draws its own arrow
 * on top of the right padding, which clipped the longest value at 172 px (review R3-1); with
 * `appearance-none` the 32 px right padding holds only the 16 px caret.
 */
export function Select({ className, children, ...rest }: ComponentProps<"select">) {
  return (
    <span className="relative block w-full min-w-0">
      <select {...rest} className={cn(controlClasses, "h-control appearance-none pr-8", className)}>
        {children}
      </select>
      <CaretDown
        size={16}
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-icon"
      />
    </span>
  );
}
