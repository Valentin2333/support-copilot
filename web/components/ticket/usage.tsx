import { Tag } from "@/components/ui/badge";
import { Disclosure } from "@/components/ui/disclosure";
import { formatLatency, formatNumber, formatUsd, plural } from "@/lib/format";
import type { LLMUsage, ToolCall } from "@/lib/schemas";

/** Cost and usage of this ticket's LLM calls (DESIGN 21.3 section 7), collapsed. */
export function CostAndUsage({ usage }: { usage: LLMUsage | null | undefined }) {
  if (!usage || usage.calls === 0) {
    return (
      <section aria-label="Cost and usage" className="space-y-1">
        <h2 className="text-heading">Cost and usage</h2>
        <p className="text-body text-fg-tertiary">No LLM calls are logged for this ticket yet.</p>
      </section>
    );
  }
  const lowerBound = usage.calls_without_cost > 0;
  const cost = `${lowerBound ? "at least " : ""}${formatUsd(usage.cost_usd)}`;
  const summary = `${plural(usage.calls, "LLM call")} · ${cost} · ${formatLatency(usage.total_latency_ms)}`;
  return (
    <Disclosure summary="Cost and usage" headingLevel={2} meta={summary} className="min-w-0">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-body">
        <Item label="Calls">{formatNumber(usage.calls)}</Item>
        <Item label="Cost (USD)">
          {cost}
          {lowerBound ? (
            <span className="block text-small text-fg-tertiary">
              {plural(usage.calls_without_cost, "call")} had no known price
            </span>
          ) : null}
        </Item>
        <Item label="Prompt tokens">{formatNumber(usage.prompt_tokens)}</Item>
        <Item label="Completion tokens">{formatNumber(usage.completion_tokens)}</Item>
        <Item label="Total tokens">
          {formatNumber(usage.total_tokens)} {usage.tokens_estimated ? <Tag>Estimated</Tag> : null}
        </Item>
        <Item label="Total latency">{formatLatency(usage.total_latency_ms)}</Item>
        <Item label="Errors">{formatNumber(usage.errors)}</Item>
        <Item label="Timeouts">{formatNumber(usage.timeouts)}</Item>
      </dl>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {usage.models.map((model) => (
          <span key={model} className="font-mono text-caption text-fg-secondary wrap-anywhere">
            {model}
          </span>
        ))}
        {usage.is_mock ? <Tag>Mock model</Tag> : null}
        {usage.fallback_used ? <Tag>Fallback model used</Tag> : null}
      </div>
    </Disclosure>
  );
}

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-small text-fg-secondary">{label}</dt>
      <dd className="tabular text-fg">{children}</dd>
    </div>
  );
}

/**
 * What the agent looked up (DESIGN 21.3 section 8): tool name, input and result. This is the
 * agent's tool use, not its reasoning; no chain of thought is stored or shown.
 */
export function AgentSteps({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return null;
  return (
    <Disclosure
      summary="Agent steps"
      headingLevel={2}
      meta={plural(calls.length, "tool call")}
      className="min-w-0"
    >
      <ol className="space-y-3">
        {calls.map((call, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: tool calls have no id and never reorder
          <li key={index} className="space-y-1 border-line border-l-2 pl-3">
            <p className="font-medium font-mono text-small text-fg">{call.tool}</p>
            {Object.keys(call.input).length > 0 ? (
              <dl className="space-y-0.5">
                {Object.entries(call.input).map(([key, value]) => (
                  <div key={key} className="flex gap-2 font-mono text-caption">
                    <dt className="text-fg-tertiary">{key}:</dt>
                    <dd className="min-w-0 text-fg-secondary wrap-anywhere">
                      {String(value ?? "null")}
                    </dd>
                  </div>
                ))}
              </dl>
            ) : null}
            <p className="plain-text text-small text-fg-secondary">{call.result}</p>
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}
