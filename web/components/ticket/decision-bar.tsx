"use client";

import { PencilSimple, XCircle } from "@phosphor-icons/react/ssr";
import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";

/**
 * The sticky decision bar (DESIGN 14.7), only on tickets awaiting approval. Its height is
 * published as --decision-bar-height so scroll padding and toasts keep clear of it.
 */
export function DecisionBar({
  editing,
  money,
  testTicket,
  busy,
  onPrimary,
  onEdit,
  onCancelEdit,
  onReject,
}: {
  editing: boolean;
  money: boolean;
  testTicket: boolean;
  busy: boolean;
  onPrimary: () => void;
  onEdit: () => void;
  onCancelEdit: () => void;
  onReject: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const root = document.documentElement;
    const observer = new ResizeObserver(() =>
      root.style.setProperty("--decision-bar-height", `${element.offsetHeight}px`),
    );
    observer.observe(element);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--decision-bar-height");
    };
  }, []);

  const primaryLabel = editing
    ? money
      ? "Review and send…"
      : "Send edited reply"
    : money
      ? "Review and approve…"
      : testTicket
        ? "Approve"
        : "Approve and send";

  return (
    <div
      ref={ref}
      data-testid="decision-bar"
      className="sticky bottom-0 z-(--z-sticky) border-line border-t bg-surface px-4 pt-3 safe-bottom short:static"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="primary"
          size="lg"
          className="lg:h-control"
          loading={busy}
          onClick={onPrimary}
          aria-keyshortcuts={editing ? "Control+Enter" : "a"}
          trailing={
            editing ? null : (
              <Kbd className="ml-1 hidden border-accent-hover bg-accent-hover text-fg-inverse xl:inline-flex">
                a
              </Kbd>
            )
          }
        >
          {primaryLabel}
        </Button>
        {editing ? (
          <Button size="lg" className="lg:h-control" onClick={onCancelEdit}>
            Cancel edit
          </Button>
        ) : (
          <Button
            size="lg"
            className="lg:h-control"
            icon={<PencilSimple size={16} aria-hidden="true" />}
            onClick={onEdit}
            aria-keyshortcuts="e"
            trailing={<Kbd className="ml-1 hidden xl:inline-flex">e</Kbd>}
          >
            Edit reply
          </Button>
        )}
        <Button
          variant="danger-secondary"
          size="lg"
          className="ml-auto lg:h-control"
          icon={<XCircle size={16} aria-hidden="true" />}
          onClick={onReject}
          aria-keyshortcuts="r"
          trailing={<Kbd className="ml-1 hidden xl:inline-flex">r</Kbd>}
        >
          Reject…
        </Button>
      </div>
      {testTicket && !editing ? (
        <p className="mt-1.5 text-small text-fg-tertiary">
          Test ticket: the reply will not be emailed.
        </p>
      ) : null}
    </div>
  );
}
