import { ArrowLeft } from "@phosphor-icons/react/ssr";
import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { DownloadMarkdown, TicketsPerDay, TopIssues } from "@/components/reports/report-client";
import { LoadError } from "@/components/states/load-error";
import { Badge } from "@/components/ui/badge";
import { ButtonLink, buttonClasses, linkClasses, plainLinkClasses } from "@/components/ui/button";
import { DataTable, NoData } from "@/components/ui/data-table";
import { type Kpi, KpiStrip } from "@/components/ui/kpi-strip";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { PageHeader, PageShell } from "@/components/ui/page";
import { Panel } from "@/components/ui/panel";
import { Tooltip } from "@/components/ui/tooltip";
import {
  addDays,
  formatDay,
  formatDuration,
  formatLatency,
  formatNumber,
  formatPercent,
  formatUsd,
  formatWeekRange,
  isMonday,
  mondayOf,
  plural,
} from "@/lib/format";
import { REPLY_STATUS, SOURCE_LABEL } from "@/lib/labels";
import { isValidDay, WEEK_STATE } from "@/lib/report-state";
import {
  REPLY_STATUSES,
  type TicketSource,
  type WeeklyMetrics,
  type WeeklyReport,
} from "@/lib/schemas";
import { getReport, listReports } from "@/lib/server/data";

type Props = { params: Promise<{ week: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { week } = await params;
  return { title: isValidDay(week) ? `Week of ${formatDay(week)}` : "Weekly report" };
}

const rate = (value: number | null, precise = false) =>
  value === null ? null : formatPercent(value, precise);

function BackLink() {
  return (
    <Link
      href="/reports"
      className={`${plainLinkClasses} inline-flex items-center gap-1 text-small`}
    >
      <ArrowLeft size={16} aria-hidden="true" />
      All reports
    </Link>
  );
}

function Missing({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <PageShell>
      <PageHeader title={title} before={<BackLink />} />
      <Notice tone="neutral" headingLevel={null} action={action}>
        {children}
      </Notice>
    </PageShell>
  );
}

function stateExplanation(metrics: WeeklyMetrics | null, report: WeeklyReport): ReactNode {
  const state = metrics?.week.state ?? (report.is_complete ? "complete" : "partial");
  switch (state) {
    case "partial":
      return "The week is not over yet; numbers will change.";
    case "open":
      return metrics ? (
        <>
          The week is over, but late emails and decisions still count until{" "}
          <LocalTime iso={metrics.week.closes_at} />.
        </>
      ) : (
        "The week is over, but late emails and decisions still count for a few days."
      );
    default:
      return (
        <>
          Final. Decisions made after <LocalTime iso={report.generated_at} /> are not included.
        </>
      );
  }
}

function WeekNav({ week, available }: { week: string; available: Set<string> }) {
  const previous = addDays(week, -7);
  const next = addDays(week, 7);
  const item = (target: string, label: string) =>
    available.has(target) ? (
      <ButtonLink
        href={`/reports/${target}`}
        variant="secondary"
        aria-label={`${label}: ${formatWeekRange(target)}`}
      >
        {label}
      </ButtonLink>
    ) : (
      <Tooltip content={`No report for ${formatWeekRange(target)}`}>
        <button
          type="button"
          aria-disabled="true"
          className={buttonClasses("secondary", "md", "text-fg-disabled")}
        >
          {label}
          <span className="sr-only">, no report for {formatWeekRange(target)}</span>
        </button>
      </Tooltip>
    );
  return (
    <nav aria-label="Other weeks" className="flex gap-2">
      {item(previous, "Previous week")}
      {item(next, "Next week")}
    </nav>
  );
}

function changeContext(volume: WeeklyMetrics["volume"]): string {
  if (volume.change === 0) return "same as previous week";
  const direction = volume.change > 0 ? "up" : "down";
  const share =
    volume.change_rate === null ? "" : ` (${formatPercent(Math.abs(volume.change_rate))})`;
  return `${direction} ${formatNumber(Math.abs(volume.change))}${share} vs previous week`;
}

function headlineKpis(m: WeeklyMetrics): Kpi[] {
  const lower = m.llm.cost_per_ticket_is_lower_bound || m.llm.calls_without_cost > 0;
  return [
    { label: "Tickets", value: formatNumber(m.volume.tickets), context: changeContext(m.volume) },
    {
      label: "Auto-approval rate",
      value: rate(m.approvals.auto_approval_rate),
      context: `${formatNumber(m.approvals.auto_approved)} auto-approved`,
    },
    {
      label: "Approval rate",
      value: rate(m.approvals.approval_rate),
      context: "approved or auto-approved, of decided tickets",
    },
    {
      label: "Time to decision",
      value:
        m.approvals.decision_time_p50_s === null
          ? null
          : formatDuration(m.approvals.decision_time_p50_s),
      context:
        m.approvals.decision_time_p90_s === null
          ? "median"
          : `median; p90 ${formatDuration(m.approvals.decision_time_p90_s)}`,
    },
    {
      label: "LLM cost",
      value:
        m.llm.cost_usd === null
          ? null
          : `${m.llm.calls_without_cost > 0 ? "at least " : ""}${formatUsd(m.llm.cost_usd)}`,
      context:
        m.llm.cost_per_ticket_usd === null
          ? "no cost per ticket"
          : `${lower ? "at least " : ""}${formatUsd(m.llm.cost_per_ticket_usd)} per ticket`,
    },
    {
      label: "Failure rate",
      value: rate(m.failures.failure_rate, true),
      context: `${plural(m.failures.failed, "ticket")} failed`,
    },
  ];
}

function aiKpis(m: WeeklyMetrics): Kpi[] {
  return [
    {
      label: "LLM calls",
      value: formatNumber(m.llm.calls),
      context: `${plural(m.llm.tickets_with_calls, "ticket")} with calls`,
    },
    {
      label: "Latency p50",
      value: m.llm.latency_p50_ms === null ? null : formatLatency(m.llm.latency_p50_ms),
      context:
        m.llm.latency_p95_ms === null ? undefined : `p95 ${formatLatency(m.llm.latency_p95_ms)}`,
    },
    {
      label: "Error rate",
      value: rate(m.llm.error_rate, true),
      context: `${plural(m.llm.errors, "error")}`,
    },
    {
      label: "Timeout rate",
      value: rate(m.llm.timeout_rate, true),
      context: `${plural(m.llm.timeouts, "timeout")}`,
    },
    {
      label: "Fallback rate",
      value: rate(m.llm.fallback_rate, true),
      context: "calls on the fallback model",
    },
    {
      label: "Tokens",
      value: formatNumber(m.llm.prompt_tokens + m.llm.completion_tokens),
      context: `${formatNumber(m.llm.prompt_tokens)} prompt, ${formatNumber(m.llm.completion_tokens)} completion`,
    },
  ];
}

function MeasureTable({
  caption,
  rows,
}: {
  caption: string;
  rows: Array<{ label: string; value: ReactNode | null }>;
}) {
  return (
    <DataTable
      caption={caption}
      rows={rows}
      rowKey={(row) => row.label}
      columns={[
        { key: "label", header: "Measure", cell: (row) => row.label },
        { key: "value", header: "Value", align: "right", cell: (row) => row.value ?? <NoData /> },
      ]}
    />
  );
}

/** Delivery (DESIGN 21.6 item 5): a sentence alone when nothing was due to be emailed. */
function DeliveryPanel({ delivery }: { delivery: WeeklyMetrics["delivery"] }) {
  if (delivery.to_send === 0) {
    return (
      <Panel title="Delivery">
        <p className="text-body text-fg-secondary">No replies were emailed this week.</p>
      </Panel>
    );
  }
  return (
    <Panel
      title="Delivery"
      description={`${plural(delivery.to_send, "reply", "replies")} to email this week. Sent ${
        rate(delivery.sent_rate) ?? "no data"
      }, failed ${rate(delivery.failed_rate, true) ?? "no data"}.`}
    >
      <DataTable
        caption="Replies by delivery state"
        rows={REPLY_STATUSES.map((status) => ({
          status,
          count: delivery.by_reply_status[status] ?? 0,
        }))}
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

function ReportBody({ metrics: m }: { metrics: WeeklyMetrics }) {
  const a = m.approvals;
  const sources = Object.entries(m.volume.by_source).filter(([, count]) => count > 0);
  return (
    <>
      <KpiStrip title="Headline numbers" items={headlineKpis(m)} />

      <div className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <TicketsPerDay volume={m.volume} />
        </div>
        <Panel title="By source" description="Where this week's tickets came from.">
          {sources.length === 0 ? (
            <p className="text-body text-fg-secondary">No tickets this week.</p>
          ) : (
            <DataTable
              caption="Tickets by source"
              rows={sources}
              rowKey={([key]) => key}
              columns={[
                {
                  key: "source",
                  header: "Source",
                  cell: ([key]) => SOURCE_LABEL[key as TicketSource] ?? key,
                },
                {
                  key: "count",
                  header: "Tickets",
                  align: "right",
                  cell: ([, count]) => formatNumber(count),
                },
              ]}
            />
          )}
        </Panel>
      </div>

      <section aria-labelledby="top-issues" className="space-y-3">
        <h2 id="top-issues" className="text-heading">
          Top issues
        </h2>
        <TopIssues topIssues={m.top_issues} />
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Approvals" description="Decisions on this week's tickets.">
          <MeasureTable
            caption="Approvals"
            rows={[
              { label: "Auto-approved", value: formatNumber(a.auto_approved) },
              { label: "Approved", value: formatNumber(a.approved) },
              { label: "Approved with edits", value: formatNumber(a.edited) },
              { label: "Rejected", value: formatNumber(a.rejected) },
              { label: "Waiting for approval", value: formatNumber(a.pending) },
              { label: "Approval rate", value: rate(a.approval_rate) },
              { label: "Auto-approval rate", value: rate(a.auto_approval_rate) },
              { label: "Edit rate", value: rate(a.edit_rate) },
              { label: "Rejection rate", value: rate(a.rejection_rate) },
            ]}
          />
        </Panel>
        <DeliveryPanel delivery={m.delivery} />
      </div>

      <section aria-labelledby="ai-heading" className="space-y-3">
        <h2 id="ai-heading" className="text-heading">
          AI cost and reliability
        </h2>
        <KpiStrip title="AI cost and reliability" items={aiKpis(m)} standalone={false} />
        <Panel
          title="Models"
          headingLevel={3}
          description="Real-model calls this week. Retries count as calls."
        >
          {m.llm.by_model.length === 0 ? (
            <p className="text-body text-fg-secondary">No real-model calls this week.</p>
          ) : (
            <DataTable
              caption="LLM calls by model"
              rows={m.llm.by_model}
              rowKey={(row) => row.model}
              columns={[
                {
                  key: "model",
                  header: "Model",
                  cell: (row) => <span className="font-mono text-small">{row.model}</span>,
                },
                {
                  key: "calls",
                  header: "Calls",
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
                  key: "cost",
                  header: "Cost (USD)",
                  align: "right",
                  cell: (row) =>
                    row.cost_usd === null ? (
                      <NoData />
                    ) : (
                      `${row.calls_without_cost > 0 ? "at least " : ""}${formatUsd(row.cost_usd)}`
                    ),
                },
                {
                  key: "p50",
                  header: "p50 latency (ms)",
                  align: "right",
                  cell: (row) =>
                    row.latency_p50_ms === null ? (
                      <NoData />
                    ) : (
                      formatNumber(Math.round(row.latency_p50_ms))
                    ),
                },
              ]}
            />
          )}
        </Panel>
      </section>

      <Panel title="Mock mode">
        <p className="text-body text-fg-secondary">
          {m.mock_llm.calls === 0
            ? "No mock-mode calls this week."
            : `${plural(m.mock_llm.calls, "mock-mode call")} for ${plural(m.mock_llm.tickets_with_calls, "ticket")}, about ${formatNumber(
                m.mock_llm.estimated_tokens,
              )} tokens, excluded above.`}
        </p>
      </Panel>

      <Panel
        title="Failures"
        description={`${plural(m.failures.failed, "ticket")} failed processing${
          m.failures.failure_rate === null
            ? "."
            : ` (${formatPercent(m.failures.failure_rate, true)} of this week's tickets).`
        }`}
      >
        {m.failures.ticket_ids.length === 0 ? (
          <p className="text-body text-fg-secondary">No ticket failed processing this week.</p>
        ) : (
          <ul className="flex flex-wrap gap-x-4 gap-y-2" aria-label="Failed tickets">
            {m.failures.ticket_ids.map((id) => (
              <li key={id}>
                <Link href={`/tickets/${id}`} className={`${linkClasses} font-mono text-small`}>
                  {id}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}

export default async function ReportPage({ params }: Props) {
  const { week } = await params;
  if (!isValidDay(week)) {
    return (
      <Missing title="Weekly report">
        There is no report for “{week.slice(0, 40)}”. Weeks are written as a date, like 2026-12-07.
      </Missing>
    );
  }
  if (!isMonday(week)) {
    const monday = mondayOf(week);
    return (
      <Missing
        title={`Week of ${formatDay(week)}`}
        action={
          <ButtonLink href={`/reports/${monday}`} size="sm">
            Week of {formatDay(monday)}
          </ButtonLink>
        }
      >
        Weekly reports start on a Monday. Try {formatDay(monday)}.
      </Missing>
    );
  }

  const [result, list] = await Promise.all([getReport(week), listReports()]);
  if (!result.ok) {
    if (result.error.kind === "not_found") {
      return (
        <Missing title={`Week of ${formatDay(week)}`}>
          There is no report for the week of {formatDay(week)}.
        </Missing>
      );
    }
    return (
      <PageShell>
        <PageHeader title={`Week of ${formatDay(week)}`} before={<BackLink />} />
        <LoadError kind={result.error.kind} />
      </PageShell>
    );
  }

  const report = result.data;
  const metrics = report.metrics;
  const available = new Set(list.ok ? list.data.map((item) => item.week_start) : []);
  const state = WEEK_STATE[metrics?.week.state ?? (report.is_complete ? "complete" : "partial")];

  return (
    <PageShell>
      <PageHeader
        before={<BackLink />}
        title={`Week of ${formatDay(week)}`}
        context={
          <>
            {formatWeekRange(week)}, UTC · Generated <LocalTime iso={report.generated_at} />
          </>
        }
        actions={
          <>
            <DownloadMarkdown weekStart={week} markdown={report.markdown} />
            <WeekNav week={week} available={available} />
          </>
        }
        after={
          <p className="flex flex-wrap items-center gap-2 text-body text-fg-secondary">
            <Badge tone={state.tone} icon={state.icon}>
              {state.label}
            </Badge>
            <span>{stateExplanation(metrics, report)}</span>
          </p>
        }
      />
      {metrics === null || report.outdated ? (
        <div className="space-y-4">
          <Notice tone="attention" headingLevel={null}>
            This report was stored by an older version of the report generator, so its metrics can't
            be shown. Regenerate it with{" "}
            <code className="font-mono text-small">
              python -m app.analytics.weekly_report --week {week}
            </code>
            .
          </Notice>
          <pre
            data-testid="report-markdown"
            className="plain-text max-w-reading overflow-x-auto rounded-md bg-surface-sunken p-4 font-mono text-caption whitespace-pre-wrap"
          >
            {report.markdown}
          </pre>
        </div>
      ) : (
        <ReportBody metrics={metrics} />
      )}
    </PageShell>
  );
}
