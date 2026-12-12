"use client";

import Link from "next/link";
import { cn } from "./cn";

/** Segmented control (DESIGN 14.15). */
const FRAME = "inline-flex rounded-md border border-line-control bg-surface";
function segmentClasses(selected: boolean) {
  return cn(
    "color-motion inline-flex h-control-sm items-center px-3 text-small whitespace-nowrap first:rounded-l-md last:rounded-r-md pointer-coarse:min-h-touch",
    "not-first:border-line-control not-first:border-l",
    selected
      ? "bg-accent-muted font-medium text-fg-on-accent-subtle"
      : "text-fg-secondary hover:bg-surface-hover",
  );
}

/** Links that change the URL (e.g. the stats window); the current one has aria-current. */
export function SegmentedLinks({
  label,
  items,
}: {
  label: string;
  items: Array<{ href: string; label: string; current: boolean }>;
}) {
  return (
    <nav aria-label={label}>
      <ul className={FRAME}>
        {items.map((item) => (
          <li key={item.href} className="contents">
            <Link
              href={item.href}
              aria-current={item.current ? "page" : undefined}
              className={segmentClasses(item.current)}
              scroll={false}
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Buttons for a local exclusive choice (e.g. chart or table); the selected one is pressed. */
export function SegmentedButtons<Value extends string>({
  legend,
  options,
  value,
  onChange,
}: {
  legend: string;
  options: Array<{ value: Value; label: string }>;
  value: Value;
  onChange: (value: Value) => void;
}) {
  return (
    <fieldset className="shrink-0">
      <legend className="sr-only">{legend}</legend>
      <div className={FRAME}>
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            aria-pressed={value === option.value}
            onClick={() => onChange(option.value)}
            className={segmentClasses(value === option.value)}
          >
            {option.label}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
