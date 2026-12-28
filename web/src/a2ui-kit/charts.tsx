"use client";

import { useMemo } from "react";
import type { CSSProperties, ReactNode } from "react";
import { areaY, barX, defineChart, dot, lineY } from "@tanstack/charts";
import type { ChartGradient, ChartTheme } from "@tanstack/charts";
import { crosshair } from "@tanstack/charts/crosshair";
import { scaleBand } from "@tanstack/charts/scales/band";
import { scaleLinear } from "@tanstack/charts/scales/linear";
import { scalePoint } from "@tanstack/charts/scales/point";
import { tooltip } from "@tanstack/charts/tooltip";
import { Chart } from "@tanstack/react-charts";
import { formatNumber, formatTick } from "./format";
import { cn } from "./utils";

export type Row = { x: string; y: number | null; series?: string };
type ChartProps = { title: string; unit: string; data: Row[] };

const SERIES_FALLBACK = "값";
const PALETTE = [
  "var(--ts-chart-1)",
  "var(--ts-chart-2)",
  "var(--ts-chart-3)",
  "var(--ts-chart-4)",
  "var(--ts-chart-5)",
  "var(--ts-chart-6)",
];
const paletteAt = (i: number) => PALETTE[((i % PALETTE.length) + PALETTE.length) % PALETTE.length];

/** Scene theme shared by every chart: muted axis text, hairline grid, the a2 palette. The colours are
 * variables (renderers.css), so a chart follows the page from light to dark without being rebuilt. */
const THEME: Partial<ChartTheme> = {
  foreground: "var(--a2-chart-fg)",
  muted: "var(--a2-chart-muted)",
  grid: "var(--a2-chart-grid)",
  background: "transparent",
  palette: PALETTE,
  focusRing: { radius: 4.5, fill: "var(--a2-surface)", strokeWidth: 2 },
};

const GRID = {
  stroke: "var(--a2-chart-grid)",
  strokeDasharray: "2 4",
} as const;

/** Tooltip chrome, read by the built-in tooltip from the chart container. */
const TOOLTIP_VARS = {
  "--ts-chart-tooltip-background": "var(--a2-tooltip-bg)",
  "--ts-chart-tooltip-color": "var(--a2-tooltip-fg)",
  "--ts-chart-tooltip-border": "var(--a2-tooltip-border)",
  "--ts-chart-tooltip-border-radius": "10px",
  "--ts-chart-tooltip-shadow": "var(--a2-tooltip-shadow)",
  "--ts-chart-tooltip-padding": "8px 10px",
  "--ts-chart-tooltip-font": "500 11.5px/1.45 var(--font-sans)",
  "--ts-chart-tooltip-max-width": "240px",
} as CSSProperties;

type LegendItem = string | { label: string; color?: string; value?: string };

function Legend({ items, className }: { items: LegendItem[]; className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-1", className)}>
      {items.map((it, i) => {
        const item = typeof it === "string" ? { label: it } : it;
        return (
          <span
            key={`${item.label}-${i}`}
            className="inline-flex min-w-0 items-center gap-1.5 text-[11.5px] text-muted-foreground"
          >
            <span
              className="size-2 shrink-0 rounded-[3px]"
              style={{ background: item.color ?? paletteAt(i) }}
            />
            <span className="truncate">{item.label}</span>
            {item.value ? <span className="tabular-nums text-foreground/85">{item.value}</span> : null}
          </span>
        );
      })}
    </div>
  );
}

function ChartFrame({
  title,
  subtitle,
  legend,
  aside,
  footer,
  children,
  className,
  empty,
}: {
  title?: string;
  subtitle?: string;
  legend?: LegendItem[];
  aside?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  empty?: boolean;
}) {
  const showLegend = !!legend && legend.length > 1;
  return (
    <figure
      className={cn(
        "a2-card a2-chart a2-enter relative flex w-full min-w-0 max-w-full flex-col gap-3 overflow-hidden px-4 pb-3 pt-3.5",
        className,
      )}
      style={TOOLTIP_VARS}
    >
      {(title || subtitle || showLegend || aside) && (
        <figcaption className="flex min-w-0 flex-wrap items-start justify-between gap-x-4 gap-y-1.5">
          <div className="min-w-0">
            {title ? (
              <div className="truncate text-[13.5px] font-semibold tracking-tight text-foreground">
                {title}
              </div>
            ) : null}
            {subtitle ? (
              <div className="mt-0.5 text-[11.5px] leading-snug text-muted-foreground">{subtitle}</div>
            ) : null}
          </div>
          {aside ?? (showLegend ? <Legend items={legend} className="pt-0.5" /> : null)}
        </figcaption>
      )}
      {empty ? <EmptyState /> : children}
      {footer && !empty ? footer : null}
    </figure>
  );
}

function EmptyState({ label = "데이터가 없습니다" }: { label?: string }) {
  return (
    <div className="a2-well grid h-36 place-items-center rounded-[10px] text-[12px] text-muted-foreground">
      <div className="flex items-center gap-2">
        <span className="a2-shimmer h-1.5 w-10 rounded-full" />
        {label}
      </div>
    </div>
  );
}

/** Width-safe wrapper for a TanStack <Chart>. */
function Plot({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("relative w-full min-w-0 [&_.ts-chart-host]:!max-w-full", className)}>{children}</div>
  );
}
const seriesName = (r: { series?: string }) => r.series ?? SERIES_FALLBACK;

/** Vertical fade per palette slot, referenced as url(#a2-fade-N). */
const FADES: ChartGradient[] = PALETTE.map((color, i) => ({
  id: `a2-fade-${i}`,
  x1: 0,
  y1: 0,
  x2: 0,
  y2: 1,
  stops: [
    { offset: 0, color, opacity: 0.34 },
    { offset: 0.65, color, opacity: 0.08 },
    { offset: 1, color, opacity: 0 },
  ],
}));

const xTicks = {
  ticks: { size: 0, padding: 8 },
  line: false,
  tickLabels: { thin: true, fontSize: 12, opacity: 1 },
} as const;
const VALUE_AXIS = {
  line: false,
  ticks: { size: 0, padding: 8, count: 5, format: formatTick },
  tickLabels: { fontSize: 12, opacity: 1 },
} as const;

function useStableSeries(rows: Row[]) {
  return useMemo(() => {
    const names = Array.from(new Set(rows.map(seriesName)));
    const range = names.map((_, i) => paletteAt(i));
    return {
      names,
      color: { domain: names, range },
      legend: names.map((label, i) => ({ label, color: range[i] })),
    };
  }, [rows]);
}

/** Points with no value on either side: a line alone would not draw them. */
const alone = (rows: Row[]) =>
  rows.filter((r, i) => {
    const joined = (other?: Row) => other?.y != null && other.series === r.series;
    return r.y !== null && !joined(rows[i - 1]) && !joined(rows[i + 1]);
  });

/** Order x categories by first appearance so string x stays in authored order. */
const xDomain = (rows: Row[]) => Array.from(new Set(rows.map((r) => r.x)));

export function LineChart(props: ChartProps) {
  const rows = props.data;
  const { names, color, legend } = useStableSeries(rows);
  const { unit } = props;
  const definition = useMemo(() => {
    const single = names.length === 1;
    const nonNegative = rows.every((r) => r.y === null || r.y >= 0);
    return defineChart({
      svgAnimation: true,
      marks: [
        ...(single && nonNegative
          ? [
              areaY(rows, {
                x: "x",
                y1: 0,
                y2: "y",
                fill: "url(#a2-fade-0)",
                fillOpacity: 1,
              }),
            ]
          : []),
        lineY(rows, {
          x: "x",
          y: "y",
          z: seriesName,
          color: seriesName,
          strokeWidth: 2,
          points: single && rows.length <= 16,
        }),
        dot(alone(rows), { x: "x", y: "y", z: seriesName, color: seriesName, r: 4 }),
        crosshair({ x: true, y: false }),
      ],
      scales: {
        x: {
          scale: () => scalePoint<string>().domain(xDomain(rows)).padding(0.25),
          axis: xTicks,
        },
        y: {
          scale: scaleLinear,
          nice: true,
          grid: GRID,
          axis: VALUE_AXIS,
        },
      },
      color,
      gradients: FADES,
      theme: THEME,
      focus: single ? "nearest-x" : "group-x",
      maxFocusDistance: Number.POSITIVE_INFINITY,
      tooltip: {
        use: tooltip,
        content: (points) => ({
          title: String(points[0]?.datum.x ?? ""),
          rows: points.map((p) => ({
            label: single ? props.title : seriesName(p.datum),
            value: formatNumber(p.datum.y, { unit }),
            color: p.color,
          })),
        }),
      },
    });
  }, [rows, names, color, unit, props.title]);
  return (
    <ChartFrame title={props.title} legend={legend} empty={rows.length === 0}>
      <Plot>
        <Chart definition={definition} height={240} ariaLabel={props.title} />
      </Plot>
    </ChartFrame>
  );
}

export function BarChart(props: ChartProps) {
  const { data: rows, title, unit } = props;
  const definition = useMemo(
    () =>
      defineChart({
        svgAnimation: true,
        marks: [barX(rows, { x: "y", y: "x", fill: paletteAt(0), radius: { end: 4 }, maxThickness: 22 })],
        scales: {
          x: { scale: scaleLinear, nice: true, grid: GRID, axis: VALUE_AXIS },
          y: {
            scale: () => scaleBand<string>().domain(xDomain(rows)).padding(0.32),
            axis: {
              ...xTicks,
              ticks: {
                size: 0,
                padding: 10,
                format: (v: string) => (v.length > 24 ? `${v.slice(0, 23)}…` : v),
              },
            },
          },
        },
        theme: THEME,
        tooltip: {
          use: tooltip,
          content: (points) => ({
            title: points[0]?.datum.x ?? "",
            rows: points.map((p) => ({
              label: title,
              value: formatNumber(p.datum.y, { unit }),
              color: paletteAt(0),
            })),
          }),
        },
      }),
    [rows, title, unit],
  );
  return (
    <ChartFrame title={title} empty={rows.length === 0}>
      <Plot>
        <Chart definition={definition} height={rows.length * 30 + 40} ariaLabel={title} />
      </Plot>
    </ChartFrame>
  );
}
