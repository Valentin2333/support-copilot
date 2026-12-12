"use client";

import { useEffect, useId, useRef, useState } from "react";
import { linkClasses } from "@/components/ui/button";
import { fromLine } from "@/lib/format";
import { Section } from "./section";

/**
 * The customer's email (DESIGN 21.3 section 2): plain text only, line breaks kept, no
 * auto-linking (a URL stays text, so nobody clicks a phishing link by accident). Long
 * emails collapse after 20 lines.
 */
export function CustomerEmail({
  name,
  email,
  body,
  untrusted,
}: {
  name: string | null;
  email: string;
  body: string;
  untrusted: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const bodyId = useId();

  // biome-ignore lint/correctness/useExhaustiveDependencies: re-measure when the text changes
  useEffect(() => {
    const element = bodyRef.current;
    if (element && !expanded) setOverflows(element.scrollHeight > element.clientHeight + 1);
  }, [body, expanded]);

  return (
    <Section title="Customer email" testId="customer-email">
      <p className="text-small text-fg-secondary wrap-anywhere">From {fromLine(name, email)}</p>
      {untrusted ? (
        <p className="text-caption font-medium text-danger-fg">Untrusted customer text</p>
      ) : null}
      {/* The padding sits on the outer box, so the clamped text box ends exactly after its
          20th line and no part of a 21st line shows in the padding (DESIGN 21.3). */}
      <div className="max-w-reading rounded-md border-line-strong border-l-2 bg-surface-sunken px-4 py-3">
        <div
          ref={bodyRef}
          id={bodyId}
          data-testid="customer-email-body"
          className={`plain-text text-prose text-fg ${expanded ? "" : "clamp-20"}`}
        >
          {body}
        </div>
      </div>
      {overflows || expanded ? (
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={bodyId}
          onClick={() => setExpanded((value) => !value)}
          className={linkClasses}
        >
          {expanded ? "Show less" : "Show full email"}
        </button>
      ) : null}
    </Section>
  );
}
