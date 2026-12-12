"use client";

import { ArrowDown, ArrowUp } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { Tag } from "@/components/ui/badge";
import { DataTable, NoData } from "@/components/ui/data-table";
import { formatNumber, formatUsd } from "@/lib/format";
import type { ModelStats } from "@/lib/schemas";

type SortKey = "calls" | "cost_usd";
type Sort = { key: SortKey; direction: "ascending" | "descending" };

function SortHeader({
  label,
  column,
  sort,
  onSort,
}: {
  label: string;
  column: SortKey;
  sort: Sort;
  onSort: (key: SortKey) => void;
}) {
  const active = sort.key === column;
  const Icon = active && sort.direction === "ascending" ? ArrowUp : ArrowDown;
  return (
    <button
      type="button"
      onClick={() => onSort(column)}
      className="inline-flex items-center gap-1 rounded-xs font-medium hover:text-fg pointer-coarse:min-h-touch"
    >
      {label}
      <Icon size={14} aria-hidden="true" className={active ? "text-fg" : "text-fg-tertiary"} />
      <span className="sr-only">
        {active ? `, sorted ${sort.direction}. Activate to reverse.` : ", activate to sort."}
      </span>
    </button>
  );
}

/** Per-model usage (DESIGN 21.4), sortable by calls and cost (DESIGN 15.1). */
export function ModelsTable({ models }: { models: ModelStats[] }) {
  const [sort, setSort] = useState<Sort>({ key: "calls", direction: "descending" });
  const onSort = (key: SortKey) =>
    setSort((current) =>
      current.key === key
        ? { key, direction: current.direction === "descending" ? "ascending" : "descending" }
        : { key, direction: "descending" },
    );
  const sign = sort.direction === "descending" ? -1 : 1;
  const rows = [...models].sort(
    (a, b) => sign * (a[sort.key] - b[sort.key]) || a.model.localeCompare(b.model),
  );
  const ariaSort = (key: SortKey) => (sort.key === key ? sort.direction : "none");

  return (
    <DataTable
      caption="LLM calls by model"
      rows={rows}
      rowKey={(row) => `${row.model}:${row.is_mock}`}
      columns={[
        {
          key: "model",
          header: "Model",
          cell: (row) => <span className="font-mono text-small">{row.model}</span>,
        },
        { key: "provider", header: "Provider", cell: (row) => row.provider ?? <NoData /> },
        {
          key: "calls",
          header: <SortHeader label="Calls" column="calls" sort={sort} onSort={onSort} />,
          sort: ariaSort("calls"),
          align: "right",
          cell: (row) => formatNumber(row.calls),
        },
        {
          key: "errors",
          header: "Errors",
          align: "right",
          cell: (row) => formatNumber(row.errors),
        },
        {
          key: "timeouts",
          header: "Timeouts",
          align: "right",
          cell: (row) => formatNumber(row.timeouts),
        },
        {
          key: "fallbacks",
          header: "Fallbacks",
          align: "right",
          cell: (row) => formatNumber(row.fallbacks),
        },
        {
          key: "tokens",
          header: "Tokens",
          align: "right",
          cell: (row) => formatNumber(row.total_tokens),
        },
        {
          key: "cost",
          header: <SortHeader label="Cost (USD)" column="cost_usd" sort={sort} onSort={onSort} />,
          sort: ariaSort("cost_usd"),
          align: "right",
          cell: (row) =>
            row.is_mock ? (
              <span className="text-fg-tertiary">Not charged</span>
            ) : row.calls_without_cost > 0 ? (
              `at least ${formatUsd(row.cost_usd)}`
            ) : (
              formatUsd(row.cost_usd)
            ),
        },
        {
          key: "p50",
          header: "p50 latency (ms)",
          align: "right",
          cell: (row) =>
            row.latency_p50_ms === null ? <NoData /> : formatNumber(Math.round(row.latency_p50_ms)),
        },
        {
          key: "p95",
          header: "p95 latency (ms)",
          align: "right",
          cell: (row) =>
            row.latency_p95_ms === null ? <NoData /> : formatNumber(Math.round(row.latency_p95_ms)),
        },
        {
          key: "mock",
          header: <span className="sr-only">Mode</span>,
          cell: (row) => (row.is_mock ? <Tag>Mock</Tag> : null),
        },
      ]}
    />
  );
}
