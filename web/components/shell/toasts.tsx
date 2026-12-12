"use client";

import { X } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { cn } from "@/components/ui/cn";
import { StateIcon } from "@/components/ui/state-icon";
import { TONE_CLASSES } from "@/components/ui/tone";
import type { Tone } from "@/lib/labels";
import { useAnnounce } from "./status-region";

type Toast = { id: number; tone: Tone; message: string; action?: { label: string; href: string } };
type ShowToast = (toast: Omit<Toast, "id">) => void;

const ToastContext = createContext<ShowToast>(() => {});
const TONE_ICON = {
  success: "CheckCircle",
  info: "Info",
  neutral: "Info",
  attention: "Warning",
  money: "CurrencyCircleDollar",
  danger: "WarningCircle",
} as const;
const DISMISS_AFTER_MS = 5_000;
const MAX_TOASTS = 3;

/**
 * Toasts (DESIGN 14.11): confirmation only, never the only way to act, never take focus.
 * Auto-dismiss after 5 s, paused while hovered or focused; at most 3. Announced through
 * the status region.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const announce = useAnnounce();

  const show = useCallback<ShowToast>(
    (toast) => {
      const id = nextId.current++;
      setToasts((current) => [...current, { ...toast, id }].slice(-MAX_TOASTS));
      announce(toast.message);
    },
    [announce],
  );
  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  return (
    <ToastContext.Provider value={show}>
      {children}
      {/* A named region, so the stack sits inside the landmark structure (axe "region"). */}
      <section aria-label="Notifications">
        <ol className="pointer-events-none toast-stack fixed inset-x-4 z-(--z-toast) flex flex-col items-center gap-2 md:inset-x-auto md:right-6 md:bottom-6 md:items-end">
          {toasts.map((toast) => (
            <ToastItem key={toast.id} toast={toast} onDismiss={() => dismiss(toast.id)} />
          ))}
        </ol>
      </section>
    </ToastContext.Provider>
  );
}

function ToastItem({ toast, onDismiss }: { toast: Toast; onDismiss: () => void }) {
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (paused) return;
    const timer = window.setTimeout(onDismiss, DISMISS_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [paused, onDismiss]);
  const tone = TONE_CLASSES[toast.tone];
  return (
    <li
      data-testid="toast"
      onPointerEnter={() => setPaused(true)}
      onPointerLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className="toast-motion pointer-events-auto flex w-full max-w-(--size-toast) items-start gap-3 rounded-lg border border-line bg-surface px-4 py-3 shadow-popover"
    >
      <StateIcon name={TONE_ICON[toast.tone]} size={20} className={cn("shrink-0", tone.icon)} />
      <p className="min-w-0 flex-1 text-body text-fg">
        {toast.message}
        {toast.action ? (
          <>
            {" "}
            <Link
              href={toast.action.href}
              className="rounded-xs text-fg-accent underline underline-offset-2"
            >
              {toast.action.label}
            </Link>
          </>
        ) : null}
      </p>
      <button
        type="button"
        aria-label="Dismiss"
        onClick={onDismiss}
        className="color-motion -mt-1 -mr-2 inline-flex size-7 shrink-0 items-center justify-center rounded-md text-icon hover:bg-surface-hover hover:text-fg pointer-coarse:size-touch"
      >
        <X size={16} aria-hidden="true" />
      </button>
    </li>
  );
}

export function useToast() {
  return useContext(ToastContext);
}
