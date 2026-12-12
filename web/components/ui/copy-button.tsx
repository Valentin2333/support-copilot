"use client";

import { Copy } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { useAnnounce } from "@/components/shell/status-region";
import { Tooltip } from "./tooltip";

/** Icon-only copy button with a matching tooltip; the result is announced. */
export function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const announce = useAnnounce();
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      announce("Copied to the clipboard.");
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      announce("Could not copy. Select the text and copy it instead.");
    }
  }
  return (
    <Tooltip content={copied ? "Copied" : label}>
      <button
        type="button"
        aria-label={label}
        onClick={copy}
        className="color-motion inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-icon hover:bg-surface-hover hover:text-fg pointer-coarse:size-touch"
      >
        <Copy size={16} aria-hidden="true" />
      </button>
    </Tooltip>
  );
}
