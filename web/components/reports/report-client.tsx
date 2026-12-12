"use client";

import { DownloadSimple } from "@phosphor-icons/react/ssr";
import { BarChart, ChartPanel, HorizontalBars } from "@/components/charts/charts";
import { useAnnounce } from "@/components/shell/status-region";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { formatAxisDay, formatNumber, formatPercent, formatWeekdayDay, plural } from "@/lib/format";
import { APPROVAL_REASON, categoryLabel } from "@/lib/labels";
import { reportFileName } from "@/lib/report-state";
import type { ApprovalReason, CountShare, WeeklyMetrics } from "@/lib/schemas";

/** Saves the stored markdown as a file; nothing is fetched again. */
export function DownloadMarkdown({ weekStart, markdown }: { weekStart: string; markdown: string }) {
  const announce = useAnnounce();
  function download() {
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = reportFileName(weekStart);
    link.click();
    URL.revokeObjectURL(url);
    announce("Report downloaded as markdown.");
  }
  return (
    <Button
      variant="secondary"
      icon={<DownloadSimple size={16} aria-hidden="true" />}
      onClick={download}
    >
      Download markdown
    </Button>
  );
}

export function TicketsPerDay({ volume }: { volume: WeeklyMetrics["volume"] }) {
  const peak = volume.by_day.reduce<(typeof volume.by_day)[number] | null>(
    (best, day) => (best === null || day.tickets > best.tickets ? day : best),
    null,
  );
  const summary =
    volume.tickets === 0
      ? "No tickets this week."
      : `${plural(volume.tickets, "ticket")}, per day (UTC)${peak ? `; busiest day ${formatWeekdayDay(peak.day)} (${formatNumber(peak.tickets)})` : ""}.`;
  return (
    <ChartPanel
      title="Tickets per day"
      summary={summary}
      chart={(labelledBy) => (
        <BarChart
          labelledBy={labelledBy}
          format={formatNumber}
          points={volume.by_day.map((day) => ({
            key: day.day,
            axisLabel: formatAxisDay(day.day),
            fullLabel: formatWeekdayDay(day.day),
            value: day.tickets,
          }))}
        />
      )}
      table={
        <DataTable
          caption="Tickets per day"
          rows={volume.by_day}
          rowKey={(day) => day.day}
          columns={[
            { key: "day", header: "Day (UTC)", cell: (day) => formatWeekdayDay(day.day) },
            {
              key: "tickets",
              header: "Tickets",
              align: "right",
              cell: (day) => formatNumber(day.tickets),
            },
          ]}
        />
      }
    />
  );
}

function CountBars({
  title,
  summary,
  rows,
  label,
  empty,
}: {
  title: string;
  summary: string;
  rows: CountShare[];
  label: (key: string) => string;
  empty: string;
}) {
  const data = rows
    .filter((row) => row.count > 0)
    .map((row) => ({ ...row, label: label(row.key) }));
  return (
    <ChartPanel
      title={title}
      summary={summary}
      chart={(labelledBy) =>
        data.length === 0 ? (
          <p className="py-8 text-center text-body text-fg-secondary">{empty}</p>
        ) : (
          <HorizontalBars
            labelledBy={labelledBy}
            format={formatNumber}
            rows={data.map((row) => ({ key: row.key, label: row.label, value: row.count }))}
          />
        )
      }
      table={
        <DataTable
          caption={title}
          rows={data}
          rowKey={(row) => row.key}
          columns={[
            { key: "label", header: "Name", cell: (row) => row.label },
            {
              key: "count",
              header: "Tickets",
              align: "right",
              cell: (row) => formatNumber(row.count),
            },
            {
              key: "share",
              header: "Share",
              align: "right",
              cell: (row) =>
                row.share === null ? (
                  <span className="text-fg-tertiary">No data</span>
                ) : (
                  formatPercent(row.share)
                ),
            },
          ]}
        />
      }
    />
  );
}

export function TopIssues({ topIssues }: { topIssues: WeeklyMetrics["top_issues"] }) {
  const topCategory = topIssues.categories[0];
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <CountBars
        title="Categories"
        summary={
          topCategory
            ? `Most common: ${categoryLabel(topCategory.key)} (${plural(topCategory.count, "ticket")}).`
            : "No classified tickets this week."
        }
        rows={topIssues.categories}
        label={categoryLabel}
        empty="No classified tickets this week."
      />
      <CountBars
        title="Approval reasons"
        summary={`${plural(topIssues.tickets_with_reasons, "ticket")} raised at least one reason.`}
        rows={topIssues.approval_reasons}
        label={(key) => APPROVAL_REASON[key as ApprovalReason]?.label ?? key}
        empty="No ticket needed approval for a reason this week."
      />
    </div>
  );
}
