import type { Metadata } from "next";
import Link from "next/link";
import { LoadError } from "@/components/states/load-error";
import { Badge, Tag } from "@/components/ui/badge";
import { linkClasses } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { LocalTime } from "@/components/ui/local-time";
import { EmptyState, PageHeader, PageShell } from "@/components/ui/page";
import { formatWeekRange } from "@/lib/format";
import { deriveWeekState, WEEK_STATE } from "@/lib/report-state";
import type { WeeklyReportSummary } from "@/lib/schemas";
import { listReports } from "@/lib/server/data";

export const metadata: Metadata = { title: "Weekly reports" };

function StateBadge({ report }: { report: WeeklyReportSummary }) {
  const state = WEEK_STATE[deriveWeekState(report.week_start, report.is_complete)];
  return (
    <Badge tone={state.tone} icon={state.icon}>
      {state.label}
    </Badge>
  );
}

function WeekLink({ report }: { report: WeeklyReportSummary }) {
  return (
    <Link href={`/reports/${report.week_start}`} className={`${linkClasses} font-medium`}>
      {formatWeekRange(report.week_start)}
    </Link>
  );
}

export default async function ReportsPage() {
  const result = await listReports();
  const header = (
    <PageHeader
      title="Weekly reports"
      context="One report per week (Monday to Sunday, UTC), generated nightly."
    />
  );
  if (!result.ok) {
    return (
      <PageShell>
        {header}
        <LoadError kind={result.error.kind} />
      </PageShell>
    );
  }
  const reports = [...result.data].sort((a, b) => b.week_start.localeCompare(a.week_start));

  return (
    <PageShell>
      {header}
      {reports.length === 0 ? (
        <EmptyState testId="reports-empty">
          No weekly reports yet. A report for the last complete week is generated every night.
        </EmptyState>
      ) : (
        <>
          <div className="hidden rounded-lg border border-line bg-surface md:block">
            <DataTable
              caption="Weekly reports"
              rows={reports}
              rowKey={(report) => report.week_start}
              columns={[
                { key: "week", header: "Week", cell: (report) => <WeekLink report={report} /> },
                { key: "state", header: "State", cell: (report) => <StateBadge report={report} /> },
                {
                  key: "generated",
                  header: "Generated",
                  cell: (report) => (
                    <LocalTime iso={report.generated_at} className="text-fg-secondary" />
                  ),
                },
                {
                  key: "outdated",
                  header: <span className="sr-only">Notes</span>,
                  cell: (report) => (report.outdated ? <Tag>Needs regenerating</Tag> : null),
                },
              ]}
            />
          </div>
          <ul
            aria-label="Weekly reports"
            className="divide-y divide-line rounded-lg border border-line bg-surface md:hidden"
          >
            {reports.map((report) => (
              <li key={report.week_start} className="space-y-1 px-4 py-3">
                <WeekLink report={report} />
                <div className="flex flex-wrap items-center gap-2">
                  <StateBadge report={report} />
                  {report.outdated ? <Tag>Needs regenerating</Tag> : null}
                </div>
                <p className="text-small text-fg-tertiary">
                  Generated <LocalTime iso={report.generated_at} />
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </PageShell>
  );
}
