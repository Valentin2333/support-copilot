"use client";

import { Info } from "@phosphor-icons/react/ssr";
import { useId, useState } from "react";
import { cn } from "@/components/ui/cn";
import { BAND_LABEL, confidenceBand, toPercent } from "@/lib/confidence";
import { categoryLabel } from "@/lib/labels";
import type { Category } from "@/lib/schemas";
import { Section } from "./section";

/**
 * What the AI understood (DESIGN 21.3 section 3). Only the short decision summary is shown:
 * there is no reasoning trace anywhere in the UI.
 */
export function Analysis({
  category,
  confidence,
  intent,
  decisionSummary,
  threshold,
}: {
  category: Category | null;
  confidence: number | null;
  intent: string | null;
  decisionSummary: string | null;
  threshold: number;
}) {
  return (
    <Section title="AI analysis" tag="AI-generated" testId="analysis">
      <dl className="space-y-3 text-body">
        <div>
          <dt className="text-small text-fg-secondary">Category</dt>
          <dd className="text-fg">{categoryLabel(category)}</dd>
        </div>
        <div>
          <dt className="flex items-center gap-1 text-small text-fg-secondary">
            Category confidence
          </dt>
          <dd>
            <ConfidenceValue confidence={confidence} threshold={threshold} />
          </dd>
        </div>
        {intent ? (
          <div>
            <dt className="text-small text-fg-secondary">What the customer wants</dt>
            <dd className="plain-text text-fg">{intent}</dd>
          </div>
        ) : null}
        {decisionSummary ? (
          <div>
            <dt className="text-small text-fg-secondary">Decision summary</dt>
            <dd className="plain-text text-fg">{decisionSummary}</dd>
          </div>
        ) : null}
      </dl>
    </Section>
  );
}

const BAND_FILL = {
  high: "bg-confidence-high",
  medium: "bg-confidence-medium",
  low: "bg-confidence-low",
};

/** "72% · Medium" plus an 80 x 6 px meter with the auto-approve threshold tick (DESIGN 17). */
function ConfidenceValue({
  confidence,
  threshold,
}: {
  confidence: number | null;
  threshold: number;
}) {
  const [helpOpen, setHelpOpen] = useState(false);
  const helpId = useId();
  const thresholdPercent = toPercent(threshold);
  const help = (
    <>
      <button
        type="button"
        aria-expanded={helpOpen}
        aria-controls={helpId}
        onClick={() => setHelpOpen((value) => !value)}
        className="color-motion inline-flex h-6 items-center gap-1 rounded-sm px-1 text-small text-fg-accent hover:bg-surface-hover pointer-coarse:min-h-touch"
      >
        <Info size={16} aria-hidden="true" />
        What is this?
      </button>
      <p id={helpId} hidden={!helpOpen} className="mt-1 max-w-reading text-small text-fg-secondary">
        How sure the AI is about the category, not about the draft. A reply is sent without a person
        only at {thresholdPercent}% or more, and only when every other check passes.
      </p>
    </>
  );
  if (confidence === null) {
    return (
      <div>
        <span className="text-fg">Not classified</span> {help}
      </div>
    );
  }
  const percent = toPercent(confidence);
  const band = confidenceBand(confidence, threshold);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="tabular text-fg">
          {percent}% ·{" "}
          <span className={band === "low" ? "font-medium text-attention-fg" : undefined}>
            {BAND_LABEL[band]}
          </span>
        </span>
        {/* biome-ignore lint/a11y/useSemanticElements: a native <meter> cannot show the auto-approve threshold tick */}
        <span
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={`${percent} percent, ${BAND_LABEL[band].toLowerCase()}. Auto-approve needs ${thresholdPercent} percent.`}
          aria-label="Category confidence"
          className="relative inline-block h-1.5 w-20 rounded-full bg-confidence-track"
        >
          <span
            className={cn("absolute inset-y-0 left-0 rounded-full", BAND_FILL[band])}
            style={{ width: `${percent}%` }}
          />
          <span
            aria-hidden="true"
            className="absolute top-1/2 h-3 w-0.5 -translate-y-1/2 bg-confidence-threshold"
            style={{ left: `calc(${thresholdPercent}% - 1px)` }}
          />
        </span>
        {help}
      </div>
    </div>
  );
}
