import { type ReactNode, useId } from "react";
import { cn } from "./cn";

export type Column<Row> = {
  key: string;
  header: ReactNode;
  align?: "left" | "right";
  cell: (row: Row) => ReactNode;
  /** A header that is a control (sortable columns): rendered as is, with aria-sort. */
  sort?: "ascending" | "descending" | "none";
};

/**
 * Data table (DESIGN 15.1): caption, column headers, 36 px rows with hairline dividers,
 * numbers right-aligned. It scrolls inside its own focusable region with the first column
 * sticky, so it never widens the page. The scroll region is a named group, not a landmark,
 * so it never repeats the name of the panel around it.
 */
export function DataTable<Row>({
  caption,
  captionHidden = true,
  columns,
  rows,
  rowKey,
  className,
}: {
  caption: string;
  captionHidden?: boolean;
  columns: Column<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  className?: string;
}) {
  const captionId = useId();
  return (
    // biome-ignore lint/a11y/useSemanticElements: a scroll container around a table is not a form fieldset; "group" names it without adding a landmark
    <div
      role="group"
      aria-labelledby={captionId}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable region must be reachable by keyboard (DESIGN 15.1)
      tabIndex={0}
      className={cn("relative overflow-x-auto focus-visible:-outline-offset-2", className)}
    >
      <table className="w-full border-collapse text-body">
        <caption
          id={captionId}
          className={captionHidden ? "sr-only" : "pb-2 text-left font-semibold text-heading"}
        >
          {caption}
        </caption>
        <thead>
          <tr>
            {columns.map((column, index) => (
              <th
                key={column.key}
                scope="col"
                aria-sort={column.sort}
                className={cn(
                  "sticky top-0 h-row border-line-strong border-b bg-surface px-3 py-2 font-medium text-caption text-fg-secondary whitespace-nowrap",
                  column.align === "right" ? "text-right" : "text-left",
                  index === 0 && "left-0 z-(--z-sticky)",
                )}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className="border-line border-b last:border-b-0">
              {columns.map((column, index) => (
                <td
                  key={column.key}
                  className={cn(
                    "h-row px-3 py-2 pointer-coarse:h-touch",
                    column.align === "right" ? "tabular text-right" : "text-left",
                    index === 0 && "sticky left-0 bg-surface",
                  )}
                >
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function NoData() {
  return <span className="text-fg-tertiary">No data</span>;
}
