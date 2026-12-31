"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { areaY, barX, barY, cell, defineChart, dot, lineY, link, ruleX, ruleY, text } from "@tanstack/charts";
import type { ChartTheme } from "@tanstack/charts";
import { crosshair } from "@tanstack/charts/crosshair";
import { group } from "@tanstack/charts/group";
import { scaleBand } from "@tanstack/charts/scales/band";
import { scaleLinear } from "@tanstack/charts/scales/linear";
import { scalePoint } from "@tanstack/charts/scales/point";
import { stack } from "@tanstack/charts/stack";
import { tooltip } from "@tanstack/charts/tooltip";
import { Chart } from "@tanstack/react-charts";
import { Figure } from "./change";
import { ChartHead } from "./chart-head";
import { formatMean, formatNumber, formatTick, labelsOf, roomFor } from "./format";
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

/** The value compared against, the whole behind its part, and the bars below the first. */
const PALE = "var(--a2-chart-pale)";

/** Scene theme shared by every chart: muted axis text, hairline grid, the a2 palette. The colours are
 * variables (src/app/globals.css), so a chart follows the page from light to dark without being rebuilt. */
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
} as const;

/** Tooltip chrome, read by the built-in tooltip from the chart container. */
const TOOLTIP_VARS = {
  "--ts-chart-tooltip-background": "var(--a2-tooltip-bg)",
  "--ts-chart-tooltip-color": "var(--a2-tooltip-fg)",
  "--ts-chart-tooltip-border": "var(--a2-tooltip-border)",
  "--ts-chart-tooltip-border-radius": "4px",
  "--ts-chart-tooltip-shadow": "var(--a2-tooltip-shadow)",
  "--ts-chart-tooltip-padding": "8px 10px",
  "--ts-chart-tooltip-font": "500 11.5px/1.45 var(--font-sans)",
  "--ts-chart-tooltip-max-width": "240px",
} as CSSProperties;

type LegendItem = string | { label: string; color?: string; value?: string };

function Legend({ items }: { items: LegendItem[] }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {items.map((it, i) => {
        const item = typeof it === "string" ? { label: it } : it;
        return (
          <span
            key={`${item.label}-${i}`}
            className="inline-flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground"
          >
            <span
              className="size-2.5 shrink-0"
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

function ChartFrame({ title, unit, subtitle, legend, aside, children, empty }: {
  title: string;
  unit: string;
  subtitle?: string;
  legend?: LegendItem[];
  aside?: ReactNode;
  children: ReactNode;
  empty?: boolean;
}) {
  const shown = aside ?? (legend && legend.length > 1 ? <Legend items={legend} /> : null);
  return (
    <figure
      className="a2-chart a2-enter relative flex w-full min-w-0 max-w-full flex-col gap-3 overflow-hidden bg-(--a2-surface)"
      style={TOOLTIP_VARS}
    >
      <ChartHead title={title} unit={unit} subtitle={subtitle} saved={!empty}>
        {shown}
      </ChartHead>
      {empty ? <EmptyState /> : children}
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

/** Flat tint under a line. */
const TINT = "color-mix(in oklch, var(--ts-chart-1) 10%, var(--a2-surface))";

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

export const MEAN = "var(--a2-mean)";

export type Mean = { label: string; value: number };

/** The name and value of the dashed line. */
export function MeanLabel({ mean, unit }: { mean: Mean; unit: string }) {
  return <Legend items={[{ label: mean.label, color: MEAN, value: formatMean(mean.value, unit) }]} />;
}

export function LineChart(props: ChartProps & { mean?: Mean }) {
  const rows = props.data;
  const { names, color, legend } = useStableSeries(rows);
  const { unit, mean } = props;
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
                fill: TINT,
                fillOpacity: 1,
              }),
            ]
          : []),
        ...(mean
          ? [ruleY([mean.value], { y: (v: number) => v, stroke: MEAN, strokeOpacity: 1, strokeWidth: 1.75, strokeDasharray: "6 4" })]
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
          scale: scalePoint<string>().domain(xDomain(rows)).padding(0.25),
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
  }, [rows, names, color, unit, mean, props.title]);
  return (
    <ChartFrame
      title={props.title}
      unit={unit}
      legend={legend}
      aside={mean && <MeanLabel mean={mean} unit={unit} />}
      empty={rows.length === 0}
    >
      <Plot>
        <Chart definition={definition} height={240} ariaLabel={props.title} />
      </Plot>
    </ChartFrame>
  );
}

const cutTo = (name: string, room: number) => (name.length > room ? `${name.slice(0, room - 1)}…` : name);

/** Shortens a name. Of two names joined by the server both stay in sight, and a short one leaves its room to the other. */
export const shortName = (name: string) => {
  const [one, other, ...rest] = name.split(" · ");
  if (other === undefined || rest.length > 0) return cutTo(name, 24);
  const half = 12;
  return [cutTo(one, Math.max(half, 2 * half - other.length)), cutTo(other, Math.max(half, 2 * half - one.length))].join(" · ");
};

const NAME_AXIS = { ...xTicks, ticks: { size: 0, padding: 10, format: shortName } } as const;

/** `upright` draws columns from left to right for values that have an order of their own.
 * `lead` means the question asked for a ranking: only the first bar keeps the full colour. */
export function BarChart(props: ChartProps & { subtitle?: string; upright?: boolean; lead?: boolean; mean?: Mean }) {
  return props.upright ? <Columns {...props} /> : <Bars {...props} />;
}

function Columns({ data: rows, title, subtitle, unit }: ChartProps & { subtitle?: string }) {
  const { ref, step } = useColumns(rows.map((r) => r.x));
  const places = useMemo(() => new Map(rows.map((r, i) => [r.x, i])), [rows]);
  const definition = useMemo(
    () =>
      defineChart({
        svgAnimation: true,
        marks: [barY(rows, { x: "x", y: "y", fill: paletteAt(0), maxThickness: 22 })],
        scales: {
          x: {
            scale: scaleBand<string>().domain(xDomain(rows)).padding(0.2),
            axis: {
              ...xTicks,
              ticks: { ...xTicks.ticks, format: (v: string) => ((places.get(v) ?? 0) % step === 0 ? v : "") },
              tickLabels: { ...xTicks.tickLabels, thin: false },
            },
          },
          y: { scale: scaleLinear, nice: true, grid: GRID, axis: VALUE_AXIS },
        },
        theme: THEME,
        focus: "nearest-x",
        maxFocusDistance: Number.POSITIVE_INFINITY,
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
    [rows, places, title, unit, step],
  );
  return (
    <ChartFrame title={title} unit={unit} subtitle={subtitle} empty={rows.length === 0}>
      <div ref={ref}>
        <Plot>
          <Chart definition={definition} height={260} ariaLabel={title} />
        </Plot>
      </div>
    </ChartFrame>
  );
}

/** Names shown on the left of the bars, and the share of the remaining width that a value takes. */
function useValueRoom(names: string[], labels: string[]) {
  const [ref, width] = useWidth();
  const name = Math.max(...names.map((x) => widthOf(shortName(x)))) + 10;
  const label = Math.max(...labels.map(widthOf)) + 10;
  return [ref, width > 0 ? Math.min(0.42, label / Math.max(1, width - name)) : 0.2] as const;
}

/** Rough width in px of a text of 12px. */
export const widthOf = (written: string) => [...written].reduce((sum, letter) => sum + (letter > "\u1100" ? 12 : /[A-Z]/.test(letter) ? 10 : 7), 0);

const isDown = (value: number | null) => (value ?? 0) < 0;

/** The value written at the end of each bar, in place of an axis. */
const valueLabels = {
  anchor: (r: { value: number | null }) => (isDown(r.value) ? "end" : "start"),
  dx: (r: { value: number | null }) => (isDown(r.value) ? -6 : 6),
  fill: () => "var(--a2-chart-fg)",
  fontSize: 12,
  fontWeight: 600,
} as const;

const zeroLine = (values: (number | null)[]) =>
  values.some(isDown) ? [ruleX([0], { x: (v: number) => v, stroke: "var(--a2-chart-muted)", strokeOpacity: 1, strokeWidth: 1 })] : [];

/** With `mean`, the values are gathered at the right edge so that its line does not cross them. */
function Bars({ data, title, subtitle, unit, lead, mean }: ChartProps & { subtitle?: string; lead?: boolean; mean?: Mean }) {
  const rows = useMemo(
    () => data.map((r, i) => ({ x: r.x, value: r.y, color: lead && i > 0 ? PALE : paletteAt(0) })),
    [data, lead],
  );
  const values = useMemo(() => data.map((r) => r.y), [data]);
  const written = useMemo(() => labelsOf(values, unit), [values, unit]);
  const [ref, room] = useValueRoom(data.map((r) => r.x), values.map((v) => (v === null ? "" : written(v))));
  const domain = useMemo(() => roomFor(mean ? [...values, mean.value] : values, room), [values, mean, room]);
  const definition = useMemo(
    () =>
      defineChart({
        svgAnimation: true,
        marks: [
          barX(rows, { x: "value", y: "x", key: (r) => r.x, fill: (r) => r.color, maxThickness: 18 }),
          ...zeroLine(values),
          ...(mean
            ? [ruleX([mean.value], { x: (v: number) => v, stroke: MEAN, strokeOpacity: 1, strokeWidth: 1.75, strokeDasharray: "6 4" })]
            : []),
          text(rows.filter((r) => r.value !== null), {
            ...valueLabels,
            ...(mean && !values.some(isDown) ? { x: () => domain[1], anchor: () => "end" as const, dx: 0 } : { x: "value" as const }),
            y: "x", key: (r) => r.x, text: (r) => written(r.value ?? 0),
          }),
        ],
        scales: {
          x: { scale: scaleLinear().domain(domain), axis: false },
          y: { scale: scaleBand<string>().domain(xDomain(data)).padding(0.28), axis: NAME_AXIS },
        },
        theme: THEME,
        tooltip: {
          use: tooltip,
          content: (points) => {
            const own = points.map((p) => p.datum).find((d) => typeof d === "object");
            return own
              ? { title: own.x, rows: [{ label: title, value: formatNumber(own.value, { unit }), color: own.color }] }
              : { rows: [] };
          },
        },
      }),
    [rows, data, values, written, domain, title, unit, mean],
  );
  return (
    <ChartFrame title={title} unit={unit} subtitle={subtitle} aside={mean && <MeanLabel mean={mean} unit={unit} />} empty={rows.length === 0}>
      <div ref={ref}>
        <Plot>
          <Chart definition={definition} height={rows.length * 28 + 12} ariaLabel={title} />
        </Plot>
      </div>
    </ChartFrame>
  );
}

type SeriesProps = {
  title: string;
  subtitle: string;
  unit: string;
  series: string[];
  data: { x: string; values: (number | null)[] }[];
};

/** Two values of each category side by side. `base` is the place of the one compared against: it is paler. */
export function PairedBars({ title, subtitle, unit, series, base, data }: SeriesProps & { base: number }) {
  const colors = useMemo(() => series.map((_, i) => (i === base ? PALE : paletteAt(0))), [series, base]);
  const values = useMemo(() => data.flatMap((d) => d.values), [data]);
  const written = useMemo(() => labelsOf(values, unit), [values, unit]);
  const [ref, room] = useValueRoom(data.map((d) => d.x), values.map((v) => (v === null ? "" : written(v))));
  const definition = useMemo(() => {
    const rows = data.flatMap((d) =>
      d.values.map((value, i) => ({ x: d.x, value, name: series[i], color: colors[i], dy: (i - (d.values.length - 1) / 2) * 15 })),
    );
    return defineChart({
      svgAnimation: true,
      marks: [
        barX(rows, {
          x: "value",
          y: "x",
          z: "name",
          key: (r) => `${r.x}\u0000${r.name}`,
          fill: (r) => r.color,
          layout: group({ padding: 0.06 }),
        }),
        ...zeroLine(values),
        text(rows.filter((r) => r.value !== null), {
          ...valueLabels, x: "value", y: "x", key: (r) => `${r.x}\u0000${r.name}`, dy: (r) => r.dy, text: (r) => written(r.value ?? 0),
        }),
      ],
      scales: {
        x: { scale: scaleLinear().domain(roomFor(values, room)), axis: false },
        y: { scale: scaleBand<string>().domain(data.map((d) => d.x)).padding(0.25), axis: NAME_AXIS },
      },
      theme: THEME,
      tooltip: {
        use: tooltip,
        content: (points) => {
          const at = points.map((p) => p.datum).find((d) => typeof d === "object")?.x;
          const own = rows.filter((r) => r.x === at);
          return {
            title: at ?? "",
            rows: own.map((r) => ({ label: r.name, value: formatNumber(r.value, { unit }), color: r.color })),
          };
        },
      },
    });
  }, [data, series, colors, values, written, room, unit]);
  return (
    <ChartFrame title={title} unit={unit} subtitle={subtitle} legend={series.map((label, i) => ({ label, color: colors[i] }))}>
      <div ref={ref}>
        <Plot>
          <Chart definition={definition} height={data.length * 42 + 12} ariaLabel={title} />
        </Plot>
      </div>
    </ChartFrame>
  );
}

const PART_LABEL = { anchor: () => "start" as const, dx: 6, fill: () => "var(--a2-chart-fg)", fontSize: 12, fontWeight: 600 } as const;

type PartRow = { x: string; whole: number | null; part: number | null; ratio: number | null };

/** The part drawn over the whole, and their ratio (%) as a dot in a panel of its own, so an amount and a ratio never look
 * alike. `series` names the whole, the part and the ratio. */
export function PartBars({ title, subtitle, unit, series, data }: Omit<SeriesProps, "data"> & { data: PartRow[] }) {
  const colors = useMemo(() => [PALE, "var(--a2-chart-total)", paletteAt(0)], []);
  const [ref, width] = useWidth();
  const isNarrow = width > 0 && width < 520;
  const names = Math.max(...data.map((d) => widthOf(shortName(d.x)))) + 10;
  const [ofWhole, ofRatio] = useMemo(() => {
    const amount = labelsOf(data.flatMap((d) => [d.whole, d.part]), unit);
    const percent = labelsOf(data.map((d) => d.ratio), "%");
    const told = (value: number | null, by: (v: number) => string) => (value === null ? "-" : by(value));
    return [(d: PartRow) => `${told(d.part, amount)} / ${told(d.whole, amount)}`, (d: PartRow) => told(d.ratio, percent)];
  }, [data, unit]);
  const inner = Math.max(1, width - (isNarrow ? 0 : 12));
  const taken = (label: (d: PartRow) => string, plot: number) =>
    width > 0 ? Math.min(0.6, (Math.max(...data.map((d) => widthOf(label(d)))) + 14) / Math.max(1, plot)) : 0.3;
  const amountRoom = taken(ofWhole, (isNarrow ? inner : (inner * 5) / 8) - names);
  const ratioRoom = taken(ofRatio, isNarrow ? inner - names : (inner * 3) / 8);
  const [amounts, ratios] = useMemo(() => {
    const y = scaleBand<string>().domain(data.map((d) => d.x)).padding(0.3);
    const base = { svgAnimation: true, theme: THEME } as const;
    const hint = {
      use: tooltip,
      content: (points: readonly { datum: PartRow }[]) => {
        const own = points[0]?.datum;
        return {
          title: own?.x ?? "",
          rows: own
            ? [
                { label: series[0], value: formatNumber(own.whole, { unit }), color: colors[0] },
                { label: series[1], value: formatNumber(own.part, { unit }), color: colors[1] },
                { label: series[2], value: formatNumber(own.ratio, { unit: "%" }), color: colors[2] },
              ]
            : [],
        };
      },
    };
    const bar = { y: "x", key: (r: PartRow) => r.x } as const;
    return [
      defineChart({
        ...base,
        marks: [
          barX(data, { ...bar, x: "whole", fill: colors[0], maxThickness: 18 }),
          barX(data, { ...bar, x: "part", fill: colors[1], maxThickness: 18 }),
          text(data.filter((d) => d.whole !== null), { ...PART_LABEL, ...bar, x: "whole", text: ofWhole }),
        ],
        scales: {
          x: { scale: scaleLinear().domain(roomFor(data.map((d) => d.whole), amountRoom)), axis: false },
          y: { scale: y, axis: NAME_AXIS },
        },
        tooltip: hint,
      }),
      defineChart({
        ...base,
        marks: [
          barX(data, { ...bar, x: "ratio", fill: colors[2], maxThickness: 2 }),
          dot(data.filter((d) => d.ratio !== null), { ...bar, x: "ratio", fill: colors[2], r: 5.5 }),
          text(data.filter((d) => d.ratio !== null), { ...PART_LABEL, ...bar, x: "ratio", dx: 12, text: ofRatio }),
        ],
        scales: {
          x: { scale: scaleLinear().domain(roomFor(data.map((d) => d.ratio), ratioRoom)), axis: false },
          y: { scale: y, axis: isNarrow ? NAME_AXIS : { ...NAME_AXIS, ticks: { size: 0, padding: 0, format: () => "" } } },
        },
        tooltip: hint,
      }),
    ];
  }, [data, series, colors, unit, isNarrow, ofWhole, ofRatio, amountRoom, ratioRoom]);
  const height = data.length * 30 + 12;
  return (
    <ChartFrame title={title} unit={unit} subtitle={subtitle} legend={series.map((label, i) => ({ label, color: colors[i] }))}>
      <div ref={ref} className={cn("grid gap-3", !isNarrow && "grid-cols-[minmax(0,5fr)_minmax(0,3fr)]")}>
        <Plot>
          <Chart definition={amounts} height={height} ariaLabel={`${series[0]}, ${series[1]}`} />
        </Plot>
        <Plot>
          <Chart definition={ratios} height={height} ariaLabel={series[2]} />
        </Plot>
      </div>
    </ChartFrame>
  );
}

/** Width in px of a number such as 88% with some air around it. */
const PERCENT_ROOM = 34;

/** The parts of each category as shares of their sum. */
export function StackedBars({ title, subtitle, unit, series, data }: SeriesProps) {
  const [ref, width] = useWidth();
  const plot = Math.max(1, width - Math.max(...data.map((d) => widthOf(shortName(d.x)))) - 10);
  const written = (PERCENT_ROOM / plot) * 100;
  const definition = useMemo(() => {
    const rows = data.flatMap((d) => {
      const sum = d.values.reduce<number>((all, value) => all + (value ?? 0), 0);
      const shares = d.values.map((value) => ((value ?? 0) / sum) * 100);
      return d.values.map((value, i) => ({
        x: d.x,
        value: value ?? 0,
        share: shares[i],
        middle: shares.slice(0, i).reduce((all, share) => all + share, 0) + shares[i] / 2,
        name: series[i],
        color: paletteAt(i),
        ink: `var(--series-${(i % PALETTE.length) + 1}-ink)`,
      }));
    });
    return defineChart({
      svgAnimation: true,
      marks: [
        barX(rows, {
          x: "share",
          y: "x",
          z: "name",
          key: (r) => `${r.x}\u0000${r.name}`,
          fill: (r) => r.color,
          layout: stack({ order: series }),
          maxThickness: 22,
        }),
        text(rows.filter((r) => r.share >= written), {
          x: "middle",
          y: "x",
          key: (r) => `${r.x}\u0000${r.name}`,
          text: (r) => `${Math.round(r.share)}%`,
          anchor: () => "middle",
          fill: (r) => r.ink,
          fontSize: 12,
          fontWeight: 600,
        }),
      ],
      scales: {
        x: { scale: scaleLinear().domain([0, 100]), axis: false },
        y: { scale: scaleBand<string>().domain(data.map((d) => d.x)).padding(0.32), axis: NAME_AXIS },
      },
      theme: THEME,
      tooltip: {
        use: tooltip,
        content: (points) => {
          const at = points[0]?.datum.x;
          const own = rows.filter((r) => r.x === at);
          return {
            title: at ?? "",
            rows: own.map((r) => ({
              label: r.name,
              value: `${formatNumber(r.share, { unit: "%" })} (${formatNumber(r.value, { unit })})`,
              color: r.color,
            })),
          };
        },
      },
    });
  }, [data, series, unit, written]);
  return (
    <ChartFrame title={title} unit="" subtitle={subtitle} legend={series.map((label, i) => ({ label, color: paletteAt(i) }))}>
      <div ref={ref}>
        <Plot>
          <Chart definition={definition} height={data.length * 30 + 12} ariaLabel={title} />
        </Plot>
      </div>
    </ChartFrame>
  );
}

type HeatmapProps = {
  title: string;
  subtitle: string;
  label: string;
  unit: string;
  xs: string[];
  ys: string[];
  values: (number | null)[][];
  low: number;
  high: number;
  clipped: boolean;
};

/** `clipped` means some cells are above `high`: they keep the darkest shade. */
export function Heatmap(props: HeatmapProps) {
  const { title, subtitle, label, unit, xs, ys, values, low, high, clipped } = props;
  const rows = useMemo(
    () =>
      ys.flatMap((y, i) =>
        xs.flatMap((x, j) => {
          const value = values[i][j];
          return value === null ? [] : [{ x, y, value }];
        }),
      ),
    [xs, ys, values],
  );
  const definition = useMemo(() => {
    const strength = (v: number) => Math.max(0, Math.min(1, (v - low) / (high - low || 1)));
    const shade = (v: unknown) => {
      const pct = Math.round(4 + Math.pow(typeof v === "number" ? strength(v) : 0, 0.8) * 96);
      return `color-mix(in oklch, var(--ts-chart-1) ${pct}%, var(--a2-heat-low))`;
    };
    const showText = xs.length <= 12 && rows.length <= 160;
    return defineChart({
      svgAnimation: true,
      marks: [
        cell(rows, {
          x: "x",
          y: "y",
          color: "value",
          key: (r) => `${r.y}\u0000${r.x}`,
          inset: 1,
          radius: 0,
          states: [
            { when: { focus: "primary" }, style: { stroke: "var(--a2-chart-focus)", strokeWidth: 1.5 } },
          ],
        }),
        ...(showText
          ? [
              text(rows, {
                x: "x",
                y: "y",
                text: (r) => formatTick(r.value),
                fill: (r) => (strength(r.value) > 0.55 ? "var(--a2-heat-ink-hi)" : "var(--a2-heat-ink-lo)"),
                fontSize: 11,
                fontWeight: 600,
              }),
            ]
          : []),
      ],
      scales: {
        x: {
          scale: scaleBand<string>().domain(xs).padding(0),
          axis: { ...xTicks, ticks: { size: 0, padding: 6 } },
        },
        y: {
          scale: scaleBand<string>().domain(ys).padding(0),
          axis: { ...xTicks, ticks: { size: 0, padding: 8 } },
        },
      },
      color: {
        resolver: {
          id: "a2-heat",
          resolve: () => ({
            type: "a2-heat",
            kind: "continuous",
            domain: [low, high],
            range: [shade(low), shade(high)],
            map: shade,
          }),
        },
      },
      theme: { ...THEME, focusRing: false },
      tooltip: {
        use: tooltip,
        content: (points) => {
          const d = points[0]?.datum;
          return d
            ? {
                title: `${d.y} · ${d.x}`,
                rows: [{ label, value: formatNumber(d.value, { unit }), color: shade(d.value) }],
              }
            : { rows: [] };
        },
      },
    });
  }, [rows, xs, ys, low, high, label, unit]);
  return (
    <ChartFrame
      title={title}
      unit={unit}
      subtitle={subtitle}
      empty={rows.length === 0}
      aside={
        <div className="flex items-center gap-2 text-[13px] tabular-nums text-muted-foreground">
          <span>{formatTick(low)}</span>
          <span
            className="h-2 w-20"
            style={{ background: "linear-gradient(90deg, var(--a2-heat-low), var(--ts-chart-1))" }}
          />
          <span>
            {formatTick(high)}
            {clipped ? " 이상" : ""}
          </span>
        </div>
      }
    >
      <Plot>
        <Chart definition={definition} height={ys.length * 28 + 36} ariaLabel={title} />
      </Plot>
    </ChartFrame>
  );
}

type SparklineProps = {
  label: string;
  unit: string;
  value: number;
  signed: boolean;
  values: number[];
  delta: number | null;
  deltaUnit: string;
  against: string;
};

export function Sparkline({ label, unit, value, signed, values, delta, deltaUnit, against }: SparklineProps) {
  const definition = useMemo(() => {
    const rows = values.map((v, i) => ({ i, v }));
    const low = Math.min(...values);
    const stroke = "var(--ts-chart-1)";
    return defineChart({
      svgAnimation: true,
      marks: [
        areaY(rows, { x: "i", y1: () => low, y2: "v", fill: TINT, fillOpacity: 1 }),
        lineY(rows, { x: "i", y: "v", stroke, strokeWidth: 1.75 }),
        dot(rows.slice(-1), {
          x: "i",
          y: "v",
          r: 2.75,
          fill: stroke,
          stroke: "var(--a2-surface)",
          strokeWidth: 1.5,
        }),
      ],
      scales: {
        x: { scale: scaleLinear, axis: false },
        y: { scale: scaleLinear, axis: false },
      },
      margin: { top: 4, right: 4, bottom: 2, left: 2 },
      theme: THEME,
    });
  }, [values]);
  return (
    <div className="a2-card a2-chart flex w-full min-w-0 flex-col gap-2 py-3">
      <div className="truncate text-[12.5px] text-muted-foreground">{label}</div>
      <div className="flex flex-col gap-0.5">
        <span className="text-[20px] font-semibold tracking-tight">
          <Figure value={value} signed={signed}>
            <span className="ml-0.5 text-[13px] font-medium">{unit}</span>
          </Figure>
        </span>
        {delta === null ? null : (
          <span className="text-[12px] tabular-nums text-muted-foreground">
            {against} {delta > 0 ? "▲ " : delta < 0 ? "▼ " : ""}
            {formatNumber(Math.abs(delta))}
            {deltaUnit}
          </span>
        )}
      </div>
      {values.length > 1 ? <Chart definition={definition} height={44} ariaLabel={label} /> : null}
    </div>
  );
}

type Step = { label: string; from: number; to: number; kind: "total" | "part" | "up" | "down" };

const STEP = {
  total: { name: "합계", color: "var(--a2-chart-total)" },
  part: { name: "몫", color: "var(--ts-chart-1)" },
  up: { name: "증가", color: "var(--a2-positive)" },
  down: { name: "감소", color: "var(--a2-negative)" },
} as const;

const shortened = (label: string) => (label.length > 18 ? `${label.slice(0, 17)}…` : label);

export function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Whether the labels fit side by side, how many columns apart they fit, and whether the columns are too narrow for
 * full-size values. */
function useColumns(labels: string[]) {
  const [ref, width] = useWidth();
  const longest = Math.max(...labels.map((label) => shortened(label).length));
  const column = (width - 60) / labels.length;
  const step = width > 60 ? Math.ceil((longest * 7.5 + 4) / column) : 1;
  return { ref, step, fits: longest * 7.5 < column, narrow: column < 56 };
}

export function Waterfall({ title, unit, steps }: { title: string; unit: string; steps: Step[] }) {
  const { ref, fits, narrow } = useColumns(steps.map((s) => s.label));
  const definition = useMemo(() => {
    const joins = steps.slice(1).map((step, i) => ({ at: steps[i].to, before: steps[i].label, after: step.label }));
    const change = (s: Step) => s.to - s.from;
    const signed = (s: Step) => (s.kind === "up" ? "+" : "");
    const highest = Math.max(0, ...steps.flatMap((s) => [s.from, s.to]));
    const lowest = Math.min(0, ...steps.flatMap((s) => [s.from, s.to]));
    return defineChart({
      svgAnimation: true,
      marks: [
        link(joins, {
          x1: "before",
          x2: "after",
          y1: "at",
          y2: "at",
          stroke: "var(--a2-chart-muted)",
          strokeOpacity: () => 0.6,
          strokeDasharray: "2 3",
        }),
        barY(steps, {
          x: "label",
          y1: "from",
          y2: "to",
          fill: (s) => STEP[s.kind].color,
          maxThickness: 56,
        }),
        text(steps, {
          x: "label",
          y: (s) => Math.max(s.from, s.to),
          text: (s) => `${signed(s)}${formatTick(change(s))}`,
          anchor: () => "middle",
          dy: () => -9,
          fill: () => "var(--a2-chart-fg)",
          fontSize: narrow ? 9 : 12,
        }),
      ],
      scales: {
        x: {
          scale: scaleBand<string>().domain(steps.map((s) => s.label)).padding(0.25),
          axis: {
            line: false,
            ticks: { size: 0, padding: 8, format: shortened },
            tickLabels: { fontSize: 12, opacity: 1, thin: false, ...(fits ? {} : { rotate: -40, anchor: "end" }) },
          },
        },
        y: {
          scale: scaleLinear().domain([lowest, highest + (highest - lowest) * 0.1]),
          axis: false,
        },
      },
      theme: THEME,
      tooltip: {
        use: tooltip,
        content: (points) => {
          const s = points.map((p) => p.datum).find((d): d is Step => "kind" in d);
          if (!s) return { rows: [] };
          return {
            title: s.label,
            rows: [
              { label: STEP[s.kind].name, value: `${signed(s)}${formatNumber(change(s), { unit })}`, color: STEP[s.kind].color },
              ...(s.kind === "total" ? [] : [{ label: "여기까지", value: formatNumber(s.to, { unit }) }]),
            ],
          };
        },
      },
    });
  }, [steps, unit, fits, narrow]);
  const kinds = (["up", "down", "part", "total"] as const).filter((kind) => steps.some((s) => s.kind === kind));
  return (
    <ChartFrame title={title} unit={unit} legend={kinds.map((kind) => ({ label: STEP[kind].name, color: STEP[kind].color }))}>
      <div ref={ref}>
        <Plot>
          <Chart definition={definition} height={fits ? 280 : 340} ariaLabel={title} />
        </Plot>
      </div>
    </ChartFrame>
  );
}
