import { CircleNotch } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "./cn";

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "ghost"
  | "ghost-canvas"
  | "danger"
  | "danger-secondary";
export type ButtonSize = "sm" | "md" | "lg";

const VARIANTS: Record<ButtonVariant, string> = {
  primary:
    "bg-accent text-fg-inverse hover:bg-accent-hover active:bg-accent-pressed disabled:bg-skeleton disabled:text-fg-disabled",
  secondary:
    "border border-line-control bg-surface text-fg hover:bg-surface-hover active:bg-surface-hover-canvas disabled:border-line disabled:text-fg-disabled",
  ghost:
    "text-fg-secondary hover:bg-surface-hover hover:text-fg active:bg-surface-hover-canvas disabled:text-fg-disabled",
  "ghost-canvas":
    "text-fg-secondary hover:bg-surface-hover-canvas hover:text-fg disabled:text-fg-disabled",
  danger:
    "bg-danger-solid text-fg-inverse hover:bg-danger-solid-hover disabled:bg-skeleton disabled:text-fg-disabled",
  "danger-secondary":
    "border border-line-control bg-surface text-danger-fg hover:bg-danger-bg disabled:border-line disabled:text-fg-disabled",
};

const SIZES: Record<ButtonSize, string> = {
  sm: "h-control-sm gap-1.5 px-2 text-small",
  md: "h-control gap-2 px-3 text-body",
  lg: "h-control-lg gap-2 px-4 text-body",
};

export function buttonClasses(
  variant: ButtonVariant = "secondary",
  size: ButtonSize = "md",
  className?: string,
) {
  return cn(
    "color-motion inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-md font-medium",
    "pointer-coarse:min-h-touch disabled:cursor-not-allowed aria-disabled:cursor-not-allowed",
    VARIANTS[variant],
    SIZES[size],
    className,
  );
}

type ButtonProps = ComponentProps<"button"> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: ReactNode;
  trailing?: ReactNode;
  /** Shows a spinner in place of the icon, keeps the label and width, ignores clicks. */
  loading?: boolean;
};

/**
 * Button (DESIGN 14.4). Loading keeps the label, swaps the icon for a spinner and sets
 * aria-busy and aria-disabled; native `disabled` is for real unavailability only.
 */
export function Button({
  variant = "secondary",
  size = "md",
  icon,
  trailing,
  loading = false,
  className,
  children,
  onClick,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      {...rest}
      aria-busy={loading || undefined}
      aria-disabled={loading || rest["aria-disabled"] || undefined}
      onClick={loading ? (event) => event.preventDefault() : onClick}
      className={buttonClasses(variant, size, className)}
    >
      {loading ? <CircleNotch size={16} aria-hidden="true" className="spin" /> : icon}
      {children}
      {trailing}
    </button>
  );
}

type ButtonLinkProps = ComponentProps<typeof Link> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: ReactNode;
};

/** A link that looks like a button (navigation, not an action). */
export function ButtonLink({
  variant = "secondary",
  size = "md",
  icon,
  className,
  children,
  ...rest
}: ButtonLinkProps) {
  return (
    <Link {...rest} className={buttonClasses(variant, size, className)}>
      {icon}
      {children}
    </Link>
  );
}

/**
 * Text links (DESIGN 15.3a, D-44): underlined at rest (1 px, 2 px offset) so they are never
 * told apart by colour alone (WCAG 1.4.1); hover and keyboard focus thicken it to 2 px.
 */
export const linkClasses =
  "color-motion rounded-xs text-fg-accent underline decoration-1 underline-offset-2 hover:decoration-2 focus-visible:decoration-2";

/**
 * The un-underlined variant, only where the container already says "navigation" and the link
 * never sits in running text: back links that start with an ArrowLeft icon (15.3a).
 */
export const plainLinkClasses =
  "color-motion rounded-xs text-fg-accent underline-offset-2 hover:underline";
