"use client";

import {
  BarChart,
  ChartPanel,
  HorizontalBars,
  LineChart,
  type Point,
} from "@/components/charts/charts";
import { DataTable, NoData } from "@/components/ui/data-table";
import {
  formatAxisDay,
  formatNumber,
  formatPercent,
  formatUsd,
  formatWeekdayDay,
  plural,
} from "@/lib/format";
import { categoryLabel } from "@/lib/labels";
import type { Stats } from "@/lib/schemas";

type Daily = Stats["daily"];

function points(daily: Daily, pick: (day: Daily[number]) => number | null): Point[] {
  return daily.map((day) => ({
    key: day.day,
    axisLabel: formatAxisDay(day.day),
    fullLabel: formatWeekdayDay(day.day),
    value: pick(day),
  }));
}

function busiest(daily: Daily, pick: (day: Daily[number]) => number) {
  return daily.reduce<Daily[number] | null>(
    (best, day) => (best === null || pick(day) > pick(best) ? day : best),
    null,
  );
}

function DailyTable({
  caption,
  daily,
  header,
  value,
}: {
  caption: string;
  daily: Daily;
  header: string;
  value: (day: Daily[number]) => string | null;
}) {
  return (
    <DataTable
      caption={caption}
      rowKey={(day) => day.day}
      rows={daily}
      columns={[
        { key: "day", header: "Day (UTC)", cell: (day) => formatWeekdayDay(day.day) },
        { key: "value", header, align: "right", cell: (day) => value(day) ?? <NoData /> },
      ]}
    />
  );
}

/** The four stats charts (DESIGN 19.1), two per row at >= 1280 px. */
export function StatsCharts({ stats }: { stats: Stats }) {
  const { daily, window } = stats;
  const days = window.days;
  const peak = busiest(daily, (day) => day.tickets);
  const ticketsSummary =
    stats.tickets.total === 0
      ? `No tickets in the last ${days} days.`
      : `${plural(stats.tickets.total, "ticket")} in the last ${days} days, per day (UTC)${
          peak ? `; busiest day ${formatWeekdayDay(peak.day)} (${formatNumber(peak.tickets)})` : ""
        }.`;

  const rated = daily.filter((day) => day.approval_rate !== null);
  const rateSummary =
    rated.length === 0
      ? "No decided tickets in this window, so there is no approval rate yet."
      : `Share of each day's decided tickets that were approved or auto-approved, per day (UTC). ${plural(rated.length, "day")} with decisions.`;

  const costPeak = busiest(daily, (day) => day.cost_usd);
  const costSummary =
    stats.llm.calls === 0
      ? "No real-model calls in this window; mock-mode calls cost nothing."
      : `${formatUsd(stats.llm.cost_usd)} known cost in the last ${days} days, per day (UTC)${
          costPeak && costPeak.cost_usd > 0
            ? `; highest ${formatWeekdayDay(costPeak.day)} (${formatUsd(costPeak.cost_usd)})`
            : ""
        }.`;

  const categories = Object.entries(stats.tickets.by_category)
    .filter(([, count]) => count > 0)
    .map(([key, count]) => ({ key, label: categoryLabel(key), value: count }))
    .sort((a, b) => b.value - a.value);
  const categorySummary = summarizeCategories(categories);

  return (
    <section aria-labelledby="charts-heading" className="space-y-3">
      <h2 id="charts-heading" className="text-heading">
        Trends
      </h2>
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartPanel
          title="Tickets per day"
          summary={ticketsSummary}
          chart={(labelledBy) => (
            <BarChart
              points={points(daily, (day) => day.tickets)}
              format={formatNumber}
              labelledBy={labelledBy}
            />
          )}
          table={
            <DailyTable
              caption="Tickets per day"
              daily={daily}
              header="Tickets"
              value={(day) => formatNumber(day.tickets)}
            />
          }
        />
        <ChartPanel
          title="Approval rate per day"
          summary={rateSummary}
          chart={(labelledBy) => (
            <LineChart
              points={points(daily, (day) => day.approval_rate)}
              format={(v) => formatPercent(v)}
              labelledBy={labelledBy}
            />
          )}
          table={
            <DailyTable
              caption="Approval rate per day"
              daily={daily}
              header="Approval rate"
              value={(day) =>
                day.approval_rate === null ? null : formatPercent(day.approval_rate)
              }
            />
          }
        />
        <ChartPanel
          title="LLM cost per day (USD)"
          summary={costSummary}
          chart={(labelledBy) => (
            <BarChart
              points={points(daily, (day) => day.cost_usd)}
              format={formatUsd}
              labelledBy={labelledBy}
            />
          )}
          table={
            <DailyTable
              caption="LLM cost per day"
              daily={daily}
              header="Cost (USD)"
              value={(day) => formatUsd(day.cost_usd)}
            />
          }
        />
        <ChartPanel
          title="Tickets by category"
          summary={categorySummary}
          chart={(labelledBy) =>
            categories.length === 0 ? (
              <p className="py-8 text-center text-body text-fg-secondary">
                No tickets in this window.
              </p>
            ) : (
              <HorizontalBars rows={categories} format={formatNumber} labelledBy={labelledBy} />
            )
          }
          table={
            <DataTable
              caption="Tickets by category"
              rows={categories}
              rowKey={(row) => row.key}
              columns={[
                { key: "category", header: "Category", cell: (row) => row.label },
                {
                  key: "count",
                  header: "Tickets",
                  align: "right",
                  cell: (row) => formatNumber(row.value),
                },
              ]}
            />
          }
        />
      </div>
    </section>
  );
}

/**
 * The category chart's summary, which is also its accessible description (DESIGN 19.2): the
 * most common category, and how many tickets have no category yet, exactly as the bars show.
 */
export function summarizeCategories(rows: Array<{ key: string; label: string; value: number }>) {
  const unclassified = rows.find((row) => row.key === "unclassified")?.value ?? 0;
  const top = rows.filter((row) => row.key !== "unclassified").sort((a, b) => b.value - a.value)[0];
  if (!top && unclassified === 0) return "No tickets in this window.";
  const parts = [
    top ? `Most common: ${top.label} (${plural(top.value, "ticket")}).` : "No classified tickets.",
  ];
  if (unclassified > 0) parts.push(`${plural(unclassified, "ticket")} not classified.`);
  return parts.join(" ");
}
