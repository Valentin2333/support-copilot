"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/kbd";
import { useAnnounce } from "./status-region";

/**
 * Keyboard shortcuts (DESIGN 22.4). Single-key shortcuts follow WCAG 2.1.4: they are off
 * while typing in a field, off while a dialog is open, and can be turned off entirely in
 * the shortcuts dialog (stored in localStorage). Modifier combinations are never taken.
 */

type Handler = () => void;
type ShortcutsApi = {
  enabled: boolean;
  setEnabled: (value: boolean) => void;
  register: (key: string, handler: Handler) => () => void;
  openHelp: () => void;
};

const STORAGE_KEY = "support-copilot:single-key-shortcuts";
const ShortcutsContext = createContext<ShortcutsApi | null>(null);

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  return target.closest("input, textarea, select, [contenteditable='true']") !== null;
}

function dialogIsOpen(): boolean {
  return document.querySelector("dialog[open]") !== null;
}

export function ShortcutsProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const announce = useAnnounce();
  const [enabled, setEnabledState] = useState(true);
  const [helpOpen, setHelpOpen] = useState(false);
  const handlers = useRef(new Map<string, Handler[]>());
  const pendingG = useRef<number | null>(null);

  useEffect(() => {
    setEnabledState(window.localStorage.getItem(STORAGE_KEY) !== "off");
  }, []);

  const setEnabled = useCallback(
    (value: boolean) => {
      setEnabledState(value);
      window.localStorage.setItem(STORAGE_KEY, value ? "on" : "off");
      announce(value ? "Single-key shortcuts are on." : "Single-key shortcuts are off.");
    },
    [announce],
  );

  const register = useCallback((key: string, handler: Handler) => {
    const list = handlers.current.get(key) ?? [];
    handlers.current.set(key, [...list, handler]);
    return () => {
      const current = handlers.current.get(key) ?? [];
      handlers.current.set(
        key,
        current.filter((item) => item !== handler),
      );
    };
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "Escape") {
        if (dialogIsOpen() || isTyping(event.target)) return;
        run("Escape", event);
        return;
      }
      if (!enabled || event.key.length !== 1) return;
      if (isTyping(event.target) || dialogIsOpen()) return;

      if (pendingG.current !== null) {
        window.clearTimeout(pendingG.current);
        pendingG.current = null;
        const destinations: Record<string, string> = {
          i: "/inbox",
          s: "/stats",
          r: "/reports",
          t: "/test-email",
        };
        const href = destinations[event.key];
        if (href) {
          event.preventDefault();
          router.push(href);
        }
        return;
      }
      if (event.key === "g") {
        pendingG.current = window.setTimeout(() => {
          pendingG.current = null;
        }, 1500);
        return;
      }
      if (event.key === "?") {
        event.preventDefault();
        setHelpOpen(true);
        return;
      }
      run(event.key, event);
    }
    function run(key: string, event: KeyboardEvent) {
      const list = handlers.current.get(key);
      const handler = list?.at(-1);
      if (handler) {
        event.preventDefault();
        handler();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [enabled, router]);

  const api = useMemo(
    () => ({ enabled, setEnabled, register, openHelp: () => setHelpOpen(true) }),
    [enabled, setEnabled, register],
  );

  return (
    <ShortcutsContext.Provider value={api}>
      {children}
      <ShortcutsDialog
        open={helpOpen}
        onClose={() => setHelpOpen(false)}
        enabled={enabled}
        onToggle={setEnabled}
      />
    </ShortcutsContext.Provider>
  );
}

export function useShortcuts(): ShortcutsApi {
  const api = useContext(ShortcutsContext);
  if (!api) throw new Error("useShortcuts needs ShortcutsProvider");
  return api;
}

/** Registers a handler for one key while `active`; the latest registration wins. */
export function useShortcut(key: string, handler: Handler, active = true) {
  const { register } = useShortcuts();
  const latest = useRef(handler);
  latest.current = handler;
  useEffect(() => {
    if (!active) return;
    return register(key, () => latest.current());
  }, [key, active, register]);
}

const SHORTCUT_ROWS: Array<{ keys: string[]; where: string; action: string; together?: boolean }> =
  [
    { keys: ["?"], where: "Anywhere", action: "Open this list" },
    { keys: ["g", "i"], where: "Anywhere", action: "Go to Inbox" },
    { keys: ["g", "s"], where: "Anywhere", action: "Go to Stats" },
    { keys: ["g", "r"], where: "Anywhere", action: "Go to Reports" },
    { keys: ["g", "t"], where: "Anywhere", action: "Go to Test email" },
    { keys: ["/"], where: "Inbox", action: "Search tickets" },
    { keys: ["j"], where: "Inbox, ticket", action: "Next ticket in the queue" },
    { keys: ["k"], where: "Inbox, ticket", action: "Previous ticket in the queue" },
    { keys: ["Enter"], where: "Queue row", action: "Open the ticket" },
    { keys: ["["], where: "Wide screens", action: "Hide or show the queue" },
    { keys: ["a"], where: "Ticket needing approval", action: "Approve (always asks first)" },
    { keys: ["e"], where: "Ticket needing approval", action: "Edit the reply" },
    { keys: ["r"], where: "Ticket needing approval", action: "Reject the draft" },
    { keys: ["Esc"], where: "Ticket", action: "Close a dialog or leave edit mode" },
    {
      keys: ["Ctrl", "Enter"],
      where: "Reply editor, dialogs, test form",
      action: "Submit (Cmd + Enter on a Mac)",
      together: true,
    },
  ];

function ShortcutsDialog({
  open,
  onClose,
  enabled,
  onToggle,
}: {
  open: boolean;
  onClose: () => void;
  enabled: boolean;
  onToggle: (value: boolean) => void;
}) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="md"
      title="Keyboard shortcuts"
      testId="shortcuts-dialog"
      footer={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <div className="flex items-start justify-between gap-4 rounded-md border border-line px-3 py-2">
        <div>
          <p id="single-key-label" className="font-medium text-fg">
            Single-key shortcuts
          </p>
          <p id="single-key-help" className="text-small text-fg-secondary">
            Letters like j, k, a and e. Turn them off if they clash with your screen reader or voice
            control.
          </p>
        </div>
        <fieldset className="shrink-0">
          <legend className="sr-only">Single-key shortcuts</legend>
          <div className="inline-flex rounded-md border border-line-control">
            {[true, false].map((value) => (
              <button
                key={String(value)}
                type="button"
                aria-pressed={enabled === value}
                aria-describedby="single-key-help"
                onClick={() => onToggle(value)}
                className={`color-motion h-control px-3 text-body first:rounded-l-md last:rounded-r-md pointer-coarse:min-h-touch ${
                  enabled === value
                    ? "bg-accent-muted font-medium text-fg-on-accent-subtle"
                    : "text-fg-secondary hover:bg-surface-hover"
                }`}
              >
                {value ? "On" : "Off"}
              </button>
            ))}
          </div>
        </fieldset>
      </div>
      <table className="w-full text-body">
        <caption className="sr-only">Keyboard shortcuts</caption>
        <thead>
          <tr className="border-line-strong border-b text-left">
            <th scope="col" className="py-2 pr-3 font-medium text-caption text-fg-secondary">
              Keys
            </th>
            <th scope="col" className="py-2 pr-3 font-medium text-caption text-fg-secondary">
              Where
            </th>
            <th scope="col" className="py-2 font-medium text-caption text-fg-secondary">
              Action
            </th>
          </tr>
        </thead>
        <tbody>
          {SHORTCUT_ROWS.map((row) => (
            <tr key={`${row.keys.join("+")}-${row.action}`} className="border-line border-b">
              <td className="py-2 pr-3 whitespace-nowrap">
                <span className="sr-only">{row.keys.join(row.together ? " plus " : " then ")}</span>
                <span className="inline-flex gap-1" aria-hidden="true">
                  {row.keys.map((key) => (
                    <Kbd key={key} always>
                      {key}
                    </Kbd>
                  ))}
                </span>
              </td>
              <td className="py-2 pr-3 text-fg-secondary">{row.where}</td>
              <td className="py-2 text-fg">{row.action}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Dialog>
  );
}
