import type { Metadata } from "next";
import { LoadError } from "@/components/states/load-error";
import { ModelsTable } from "@/components/stats/models-table";
import { StatsCharts } from "@/components/stats/stats-charts";
import { TodaySpend } from "@/components/stats/today-spend";
import { Badge } from "@/components/ui/badge";
import { DataTable } from "@/components/ui/data-table";
import { type Kpi, KpiStrip } from "@/components/ui/kpi-strip";
import { LocalTime } from "@/components/ui/local-time";
import { EmptyState, PageHeader, PageShell } from "@/components/ui/page";
import { Panel } from "@/components/ui/panel";
import { SegmentedLinks } from "@/components/ui/segmented";
import {
  formatDuration,
  formatLatency,
  formatNumber,
  formatPercent,
  formatUsd,
  plural,
} from "@/lib/format";
import { REPLY_STATUS } from "@/lib/labels";
import { REPLY_STATUSES, type Stats } from "@/lib/schemas";
import {
  getStats,
  getTicketCounts,
  readDashboardConfig,
  STATS_WINDOWS,
  type StatsWindow,
} from "@/lib/server/data";

export const metadata: Metadata = { title: "Stats" };

function parseWindow(raw: string | string[] | undefined): StatsWindow {
  const value = Number(Array.isArray(raw) ? raw[0] : raw);
  return (STATS_WINDOWS as readonly number[]).includes(value) ? (value as StatsWindow) : 7;
}

const rate = (value: number | null, precise = false) =>
  value === null ? null : formatPercent(value, precise);

/**
 * "Needs approval now" is the live count from GET /tickets/summary, the same source as the
 * Inbox badge (DESIGN 21.4, D-31). Without it, the windowed figure is labelled as windowed.
 */
function needsApprovalKpi(stats: Stats, liveAwaiting: number | null): Kpi {
  const days = stats.window.days;
  const pending = formatNumber(stats.approvals.pending);
  if (liveAwaiting === null) {
    return {
      label: `Needs approval, received in the last ${days} days`,
      value: pending,
      testId: "kpi-needs-approval",
    };
  }
  return {
    label: "Needs approval now",
    value: formatNumber(liveAwaiting),
    context: `${pending} of them received in the last ${days} days`,
    testId: "kpi-needs-approval",
  };
}

function decisionKpis(stats: Stats, liveAwaiting: number | null): Kpi[] {
  const a = stats.approvals;
  const decided = a.auto_approved + a.approved + a.edited + a.rejected;
  return [
    needsApprovalKpi(stats, liveAwaiting),
    { label: "Tickets", value: formatNumber(stats.tickets.total) },
    {
      label: "Auto-approved",
      value: rate(a.auto_approval_rate),
      context: `${formatNumber(a.auto_approved)} of ${formatNumber(decided + a.pending)}`,
    },
    {
      label: "Approval rate",
      value: rate(a.approval_rate),
      context: "approved or auto-approved, of decided tickets",
    },
    {
      label: "Edit rate",
      value: rate(a.edit_rate),
      context: `${formatNumber(a.edited)} approved with edits`,
    },
    {
      label: "Rejection rate",
      value: rate(a.rejection_rate),
      context: `${formatNumber(a.rejected)} rejected`,
    },
    {
      label: "Time to decision",
      value: a.turnaround_p50_s === null ? null : formatDuration(a.turnaround_p50_s),
      context:
        a.turnaround_p95_s === null
          ? "median"
          : `median; p95 ${formatDuration(a.turnaround_p95_s)}`,
    },
  ];
}

function aiKpis(stats: Stats): Kpi[] {
  const llm = stats.llm;
  const real = llm.calls > 0;
  const lowerBound = llm.calls_without_cost > 0;
  return [
    {
      label: "LLM cost",
      value: real ? `${lowerBound ? "at least " : ""}${formatUsd(llm.cost_usd)}` : null,
      context: !real
        ? "no real-model calls"
        : lowerBound
          ? `${plural(llm.calls_without_cost, "call")} had no known price`
          : `${plural(llm.calls, "call")}`,
    },
    {
      label: "Cost per ticket",
      value:
        llm.cost_per_ticket_usd === null
          ? null
          : `${lowerBound ? "at least " : ""}${formatUsd(llm.cost_per_ticket_usd)}`,
      context: `${plural(llm.tickets_with_calls, "ticket")} with calls`,
    },
    {
      label: "Latency p50",
      value: llm.latency_p50_ms === null ? null : formatLatency(llm.latency_p50_ms),
      context: llm.latency_p95_ms === null ? undefined : `p95 ${formatLatency(llm.latency_p95_ms)}`,
    },
    {
      label: "Error rate",
      value: rate(llm.error_rate, true),
      context:
        llm.timeout_rate === null ? undefined : `timeouts ${formatPercent(llm.timeout_rate, true)}`,
    },
    {
      label: "Fallback rate",
      value: rate(llm.fallback_rate, true),
      context: "calls on the fallback model",
    },
  ];
}

function DeliveryTable({ stats }: { stats: Stats }) {
  const rows = REPLY_STATUSES.map((status) => ({
    status,
    count: stats.tickets.by_reply_status[status] ?? 0,
  }));
  return (
    <Panel
      title="Reply delivery"
      description="Tickets in this window by reply state. Only tickets from the email workflow are emailed."
    >
      <DataTable
        caption="Reply delivery"
        rows={rows}
        rowKey={(row) => row.status}
        columns={[
          {
            key: "status",
            header: "Status",
            cell: (row) => (
              <Badge tone={REPLY_STATUS[row.status].tone} icon={REPLY_STATUS[row.status].icon}>
                {REPLY_STATUS[row.status].label}
              </Badge>
            ),
          },
          {
            key: "count",
            header: "Tickets",
            align: "right",
            cell: (row) => formatNumber(row.count),
          },
        ]}
      />
    </Panel>
  );
}

export default async function StatsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const days = parseWindow((await searchParams).days);
  const [result, counts, config] = await Promise.all([
    getStats(days),
    getTicketCounts(),
    readDashboardConfig(),
  ]);
  const liveAwaiting = counts.ok ? (counts.data.by_status.awaiting_approval ?? 0) : null;

  const windowControl = (
    <SegmentedLinks
      label="Time window"
      items={STATS_WINDOWS.map((n) => ({
        href: `/stats?days=${n}`,
        label: `${n} days`,
        current: n === days,
      }))}
    />
  );

  if (!result.ok) {
    return (
      <PageShell>
        <PageHeader title="Stats" context={`Last ${days} days, UTC.`} actions={windowControl} />
        <LoadError kind={result.error.kind} />
      </PageShell>
    );
  }

  const stats = result.data;
  const empty = stats.tickets.total === 0 && stats.llm.calls === 0 && stats.llm.mock_calls === 0;
  return (
    <PageShell>
      <PageHeader
        title="Stats"
        context={
          <>
            Last {days} days, UTC. Computed <LocalTime iso={stats.window.until} />.
          </>
        }
        actions={windowControl}
      />
      {empty ? (
        <EmptyState
          testId="stats-empty"
          action={{ href: "/test-email", label: "Send a test email" }}
        >
          No tickets in the last {days} days.
        </EmptyState>
      ) : (
        <>
          <div className="space-y-3">
            <KpiStrip
              title={`Tickets and decisions · last ${days} days`}
              items={decisionKpis(stats, liveAwaiting)}
            />
            <div className="space-y-2">
              <KpiStrip
                title={`AI cost and reliability · last ${days} days`}
                items={aiKpis(stats)}
              />
              {stats.llm.mock_calls > 0 ? (
                <p className="text-small text-fg-tertiary">
                  {plural(stats.llm.mock_calls, "mock-mode call")}{" "}
                  {stats.llm.mock_calls === 1 ? "is" : "are"} excluded from cost, latency and rates.
                </p>
              ) : null}
              <TodaySpend budget={config?.llm_budget ?? null} />
            </div>
          </div>
          <StatsCharts stats={stats} />
          <div className="grid gap-4 xl:grid-cols-3">
            <DeliveryTable stats={stats} />
            <Panel
              title="Models"
              description="Every LLM call in this window, real and mock. Retries count as calls."
              className="xl:col-span-2"
            >
              {stats.llm.by_model.length === 0 ? (
                <p className="text-body text-fg-secondary">No LLM calls in this window.</p>
              ) : (
                <ModelsTable models={stats.llm.by_model} />
              )}
            </Panel>
          </div>
        </>
      )}
    </PageShell>
  );
}
