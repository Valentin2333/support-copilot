"use client";

import { PencilSimple, XCircle } from "@phosphor-icons/react/ssr";
import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { decisionBarCopy, type SendMode } from "@/lib/demo-copy";

/**
 * The sticky decision bar (DESIGN 14.7), only on tickets awaiting approval. Its height is
 * published as --decision-bar-height so scroll padding and toasts keep clear of it.
 */
export function DecisionBar({
  editing,
  money,
  mode,
  busy,
  onPrimary,
  onEdit,
  onCancelEdit,
  onReject,
}: {
  editing: boolean;
  money: boolean;
  /** Where an approved reply goes; test and demo replies are never emailed (D-49). */
  mode: SendMode;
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

  const { primary: primaryLabel, helper } = decisionBarCopy(mode, { editing, money });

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
              <Kbd className="ml-1 border-accent-hover bg-accent-hover text-fg-inverse">a</Kbd>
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
            trailing={<Kbd className="ml-1">e</Kbd>}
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
          trailing={<Kbd className="ml-1">r</Kbd>}
        >
          Reject…
        </Button>
      </div>
      {helper ? (
        <p className="mt-1.5 text-small text-fg-tertiary" data-testid="decision-bar-helper">
          {helper}
        </p>
      ) : null}
    </div>
  );
}
