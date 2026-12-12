"use client";

import { X } from "@phosphor-icons/react/ssr";
import { type ReactNode, type RefObject, useEffect, useId, useRef } from "react";
import { cn } from "./cn";
import { Tooltip } from "./tooltip";

/**
 * Modal dialog on the native <dialog> element with showModal() (DESIGN 15.5): focus is
 * trapped by the browser, Esc closes, the top layer needs no z-index. Focus goes to
 * `initialFocus` (or the title) on open and back to the trigger on close. Clicking the
 * scrim closes only while nothing has been changed (`dirty`).
 */
export function Dialog({
  open,
  onClose,
  title,
  children,
  footer,
  size = "sm",
  initialFocus,
  dirty = false,
  onSubmitShortcut,
  testId,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  footer: ReactNode;
  size?: "sm" | "md";
  initialFocus?: RefObject<HTMLElement | null>;
  dirty?: boolean;
  /** Ctrl/Cmd + Enter inside the dialog (DESIGN 22.4). */
  onSubmitShortcut?: () => void;
  testId?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const bodyId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      returnFocus.current = document.activeElement as HTMLElement | null;
      dialog.showModal();
      (initialFocus?.current ?? titleRef.current)?.focus();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, initialFocus]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const onNativeClose = () => {
      const target = returnFocus.current;
      returnFocus.current = null;
      if (target?.isConnected) target.focus();
    };
    dialog.addEventListener("close", onNativeClose);
    return () => dialog.removeEventListener("close", onNativeClose);
  }, []);

  return (
    <dialog
      ref={ref}
      data-testid={testId}
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === ref.current && !dirty) onClose();
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && onSubmitShortcut) {
          event.preventDefault();
          onSubmitShortcut();
        }
      }}
      className={cn(
        "dialog-motion m-auto max-w-none overflow-hidden rounded-lg bg-surface p-0 text-fg shadow-dialog",
        "open:flex open:flex-col",
        size === "sm" ? "dialog-size-sm" : "dialog-size-md",
      )}
    >
      <div className="flex items-start justify-between gap-4 px-6 pt-5 pb-3">
        <h2 ref={titleRef} id={titleId} tabIndex={-1} className="text-title">
          {title}
        </h2>
        <Tooltip content="Close">
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="color-motion -mt-1 -mr-2 inline-flex size-8 items-center justify-center rounded-md text-icon hover:bg-surface-hover hover:text-fg pointer-coarse:size-touch"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </Tooltip>
      </div>
      <div
        id={bodyId}
        className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 pb-2 text-body text-fg-secondary"
      >
        {children}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2 px-6 pt-4 pb-5">{footer}</div>
    </dialog>
  );
}
