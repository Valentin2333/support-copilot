"use client";

import { BookOpenText } from "@phosphor-icons/react/ssr";
import { Badge, Tag } from "@/components/ui/badge";
import { CopyButton } from "@/components/ui/copy-button";
import { Disclosure } from "@/components/ui/disclosure";
import { citationPath } from "@/lib/citation-path";
import type { Citation } from "@/lib/schemas";
import { Section } from "./section";

/** The policy chunks the draft cites (DESIGN 18): the evidence for the reply. */
export function Citations({ citations }: { citations: Citation[] }) {
  return (
    <Section title={`Policies cited (${citations.length})`} testId="citations">
      {citations.length === 0 ? (
        <p className="text-body text-fg-tertiary">No policy was cited for this draft.</p>
      ) : (
        <ol className="space-y-4">
          {citations.map((citation, index) => (
            <li key={citation.chunk_id} className="flex gap-3">
              <span
                className="tabular w-6 shrink-0 pt-px text-small text-fg-tertiary"
                aria-hidden="true"
              >
                [{index + 1}]
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <p className="flex items-start gap-1.5 font-medium text-body text-fg">
                  <BookOpenText
                    size={16}
                    aria-hidden="true"
                    className="mt-0.5 shrink-0 text-icon"
                  />
                  <span>{citationPath(citation.doc_title, citation.heading)}</span>
                </p>
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-mono text-caption text-fg-secondary wrap-anywhere">
                    {citation.chunk_id}
                  </span>
                  <CopyButton value={citation.chunk_id} label="Copy chunk id" />
                  <span className="tabular text-caption text-fg-tertiary">
                    Match {citation.score.toFixed(2)}
                  </span>
                  {citation.is_current === false ? (
                    <Badge tone="attention" icon="Warning">
                      Policy changed since this draft
                    </Badge>
                  ) : null}
                  {citation.is_current === null ? <Tag>No longer indexed</Tag> : null}
                </p>
                <Disclosure
                  summary="Show policy text"
                  defaultOpen={citations.length <= 2 || index === 0}
                  buttonClassName="text-small text-fg-accent"
                >
                  <div className="plain-text max-w-reading rounded-md bg-surface-sunken px-3 py-2 text-body text-fg">
                    {citation.content}
                  </div>
                </Disclosure>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Section>
  );
}
