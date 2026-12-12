"use client";

import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cn } from "@/components/ui/cn";
import { SegmentedButtons } from "@/components/ui/segmented";

/**
 * Hand-built charts (DESIGN 19; no chart library, D-10): vertical bars, a line with gaps for
 * missing days, and horizontal bars with direct labels. No animation. Every chart sits in a
 * ChartPanel whose table view carries the same data for keyboard and screen reader users.
 */

export type Point = { key: string; axisLabel: string; fullLabel: string; value: number | null };

const HEIGHT = 200;
const PAD = { top: 8, right: 8, bottom: 24, left: 44 };

/** 0 and 3 to 5 "nice" gridline values covering `max`. */
export function niceTicks(max: number, fixedMax?: number): number[] {
  if (fixedMax !== undefined)
    return [0, fixedMax * 0.25, fixedMax * 0.5, fixedMax * 0.75, fixedMax];
  if (max <= 0) return [0, 1];
  const rough = max / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step =
    [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((candidate) => candidate >= rough) ?? rough;
  const ticks: number[] = [];
  for (let value = 0; value < max + step * 0.999; value += step)
    ticks.push(Number(value.toPrecision(12)));
  if (ticks.length < 2) ticks.push(step);
  return ticks;
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

type Hover = { x: number; y: number; text: string } | null;

function ChartTooltip({ hover }: { hover: Hover }) {
  if (!hover) return null;
  return (
    <div
      role="presentation"
      className="pointer-events-none absolute z-(--z-tooltip) w-max max-w-(--size-tooltip) -translate-x-1/2 -translate-y-full rounded-sm bg-surface-inverse px-2 py-1 text-caption text-fg-inverse shadow-popover"
      style={{ left: hover.x, top: hover.y - 6 }}
    >
      {hover.text}
    </div>
  );
}

function YAxis({
  ticks,
  scale,
  width,
  format,
}: {
  ticks: number[];
  scale: (v: number) => number;
  width: number;
  format: (v: number) => string;
}) {
  return (
    <g>
      {ticks.map((tick) => (
        <g key={tick}>
          <line
            x1={PAD.left}
            x2={width - PAD.right}
            y1={scale(tick)}
            y2={scale(tick)}
            className={tick === 0 ? "stroke-viz-axis" : "stroke-viz-grid"}
            strokeWidth={1}
            shapeRendering="crispEdges"
          />
          <text
            x={PAD.left - 6}
            y={scale(tick)}
            dy="0.32em"
            textAnchor="end"
            className="tabular fill-fg-tertiary text-caption"
          >
            {format(tick)}
          </text>
        </g>
      ))}
    </g>
  );
}

function XLabels({
  points,
  x,
  every,
}: {
  points: Point[];
  x: (i: number) => number;
  every: number;
}) {
  return (
    <g>
      {points.map((point, index) =>
        index % every === 0 ? (
          <text
            key={point.key}
            x={x(index)}
            y={HEIGHT - 6}
            textAnchor="middle"
            className="tabular fill-fg-tertiary text-caption"
          >
            {point.axisLabel}
          </text>
        ) : null,
      )}
    </g>
  );
}

function labelStep(count: number, width: number) {
  const fits = Math.max(1, Math.floor((width - PAD.left) / 44));
  return Math.max(1, Math.ceil(count / fits));
}

/** Vertical bars, e.g. tickets per day. */
export function BarChart({
  points,
  format,
  labelledBy,
}: {
  points: Point[];
  format: (value: number) => string;
  labelledBy: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<Hover>(null);
  const max = Math.max(0, ...points.map((p) => p.value ?? 0));
  const ticks = niceTicks(max);
  const top = ticks.at(-1) ?? 1;
  const scale = (value: number) => PAD.top + (1 - value / top) * (HEIGHT - PAD.top - PAD.bottom);
  const band = points.length > 0 ? (width - PAD.left - PAD.right) / points.length : 0;
  const barWidth = band * 0.65;
  const x = (index: number) => PAD.left + band * index + band / 2;

  return (
    <div ref={ref} className="relative" onPointerLeave={() => setHover(null)}>
      {width > 0 ? (
        // biome-ignore lint/a11y/noSvgWithoutTitle: named by the panel's title and summary through aria-labelledby
        <svg
          role="img"
          aria-labelledby={labelledBy}
          width={width}
          height={HEIGHT}
          className="block overflow-visible"
        >
          <YAxis ticks={ticks} scale={scale} width={width} format={format} />
          {points.map((point, index) => {
            const value = point.value ?? 0;
            const y = scale(value);
            const h = scale(0) - y;
            const left = x(index) - barWidth / 2;
            const r = Math.min(2, h, barWidth / 2);
            return (
              <g key={point.key}>
                {h > 0 ? (
                  <path
                    d={`M${left},${scale(0)} V${y + r} Q${left},${y} ${left + r},${y} H${left + barWidth - r} Q${left + barWidth},${y} ${left + barWidth},${y + r} V${scale(0)} Z`}
                    className="fill-viz-1"
                  />
                ) : null}
                <rect
                  x={x(index) - band / 2}
                  y={PAD.top}
                  width={band}
                  height={HEIGHT - PAD.top - PAD.bottom}
                  fill="transparent"
                  onPointerEnter={() =>
                    setHover({ x: x(index), y, text: `${point.fullLabel}: ${format(value)}` })
                  }
                  onPointerDown={() =>
                    setHover({ x: x(index), y, text: `${point.fullLabel}: ${format(value)}` })
                  }
                />
              </g>
            );
          })}
          <XLabels points={points} x={x} every={labelStep(points.length, width)} />
        </svg>
      ) : (
        <div style={{ height: HEIGHT }} />
      )}
      <ChartTooltip hover={hover} />
    </div>
  );
}

/** A rate per day (0 to 100%), points joined by a line; missing days are gaps, never zero. */
export function LineChart({
  points,
  format,
  labelledBy,
}: {
  points: Point[];
  format: (value: number) => string;
  labelledBy: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<Hover>(null);
  const ticks = niceTicks(1, 1);
  const scale = (value: number) => PAD.top + (1 - value) * (HEIGHT - PAD.top - PAD.bottom);
  const band = points.length > 0 ? (width - PAD.left - PAD.right) / points.length : 0;
  const x = (index: number) => PAD.left + band * index + band / 2;

  const segments: string[] = [];
  let current = "";
  points.forEach((point, index) => {
    if (point.value === null) {
      if (current) segments.push(current);
      current = "";
      return;
    }
    current += `${current ? "L" : "M"}${x(index)},${scale(point.value)} `;
  });
  if (current) segments.push(current);

  return (
    <div ref={ref} className="relative" onPointerLeave={() => setHover(null)}>
      {width > 0 ? (
        // biome-ignore lint/a11y/noSvgWithoutTitle: named by the panel's title and summary through aria-labelledby
        <svg
          role="img"
          aria-labelledby={labelledBy}
          width={width}
          height={HEIGHT}
          className="block overflow-visible"
        >
          <YAxis
            ticks={ticks}
            scale={scale}
            width={width}
            format={(v) => `${Math.round(v * 100)}%`}
          />
          {segments.map((d) => (
            <path
              key={d}
              d={d}
              fill="none"
              strokeWidth={2}
              strokeLinejoin="round"
              className="stroke-viz-1"
            />
          ))}
          {points.map((point, index) =>
            point.value === null ? null : (
              <circle
                key={point.key}
                cx={x(index)}
                cy={scale(point.value)}
                r={4}
                strokeWidth={2}
                className="fill-viz-1 stroke-surface"
                onPointerEnter={() =>
                  setHover({
                    x: x(index),
                    y: scale(point.value ?? 0),
                    text: `${point.fullLabel}: ${format(point.value ?? 0)}`,
                  })
                }
                onPointerDown={() =>
                  setHover({
                    x: x(index),
                    y: scale(point.value ?? 0),
                    text: `${point.fullLabel}: ${format(point.value ?? 0)}`,
                  })
                }
              />
            ),
          )}
          <XLabels points={points} x={x} every={labelStep(points.length, width)} />
        </svg>
      ) : (
        <div style={{ height: HEIGHT }} />
      )}
      <ChartTooltip hover={hover} />
    </div>
  );
}

/**
 * Horizontal bars, sorted descending, labelled directly (the label carries the meaning).
 * Every row is a subgrid of one list grid, so all bars start at the same x whatever the
 * width of each row's number (DESIGN 19.2).
 */
export function HorizontalBars({
  rows,
  format,
  labelledBy,
}: {
  rows: Array<{ key: string; label: string; value: number }>;
  format: (value: number) => string;
  labelledBy: string;
}) {
  const sorted = [...rows].sort((a, b) => b.value - a.value);
  const max = Math.max(1, ...sorted.map((row) => row.value));
  return (
    <div role="img" aria-labelledby={labelledBy}>
      <ul className="grid grid-cols-hbar gap-x-3 gap-y-2 text-small" aria-hidden="true">
        {sorted.map((row) => (
          <li key={row.key} className="col-span-full grid grid-cols-subgrid items-center">
            <span className="text-fg-secondary">{row.label}</span>
            <span className="h-4 border-viz-axis border-l">
              <span
                className="block h-full rounded-r-xs bg-viz-1"
                style={{ width: `${(row.value / max) * 100}%` }}
              />
            </span>
            <span className="tabular text-right text-fg">{format(row.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Panel for one chart (DESIGN 19.2): title, a one-line summary (also the chart's accessible
 * description) and a Chart / Table switch.
 */
export function ChartPanel({
  title,
  summary,
  chart,
  table,
  className,
}: {
  title: string;
  summary: string;
  chart: (labelledBy: string) => ReactNode;
  table: ReactNode;
  className?: string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const titleId = useId();
  const summaryId = useId();
  return (
    <section
      aria-labelledby={titleId}
      className={cn("min-w-0 space-y-3 rounded-lg border border-line bg-surface p-4", className)}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 id={titleId} className="text-heading">
            {title}
          </h3>
          <p id={summaryId} className="text-small text-fg-secondary">
            {summary}
          </p>
        </div>
        <SegmentedButtons
          legend={`Show ${title.toLowerCase()} as`}
          options={[
            { value: "chart", label: "Chart" },
            { value: "table", label: "Table" },
          ]}
          value={view}
          onChange={setView}
        />
      </div>
      {view === "chart" ? chart(`${titleId} ${summaryId}`) : table}
    </section>
  );
}
