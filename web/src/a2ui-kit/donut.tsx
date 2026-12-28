'use client';

import {useState} from 'react';
import {formatNumber} from './format';
import {SaveSvg} from './save-svg';

type Slice = {label: string; value: number; rest: boolean};

const RADIUS = 62;
const WIDTH = 24;
const GAP = 2;
const ROUND = 2 * Math.PI * RADIUS;

/** 0보다 크지만 반올림하면 0이 되는 몫은 `0.1% 미만`으로 적는다. */
function percent(value: number, total: number): string {
  const share = (value / total) * 100;
  if (value > 0 && share < 0.05) return '0.1% 미만';
  return `${share.toFixed(1)}%`;
}

export function Donut({title, unit, slices, total}: {title: string; unit: string; slices: Slice[]; total: number}) {
  const [focused, setFocused] = useState<number | null>(null);
  const color = (place: number) => (slices[place]?.rest ? 'var(--a2-chart-muted)' : `var(--ts-chart-${place + 1})`);
  const starts = slices.map((_, place) => slices.slice(0, place).reduce((sum, slice) => sum + slice.value, 0) / total);
  const shown = focused === null ? null : slices[focused];
  return (
    <figure className="a2-card a2-chart flex w-full min-w-0 flex-col gap-3 px-4 pb-4 pt-3.5">
      <figcaption className="flex items-start justify-between text-[13.5px] font-semibold tracking-tight">
        {title}
        <SaveSvg name={title} />
      </figcaption>
      <div className="flex flex-wrap items-center justify-center gap-x-10 gap-y-4">
        <svg viewBox="0 0 160 160" className="size-[200px] shrink-0" role="img" aria-label={title}>
          <g transform="rotate(-90 80 80)">
            {slices.map((slice, place) => (
              <circle
                key={slice.label}
                cx={80}
                cy={80}
                r={RADIUS}
                fill="none"
                stroke={color(place)}
                strokeWidth={WIDTH}
                strokeDasharray={`${Math.max((slice.value / total) * ROUND - GAP, slice.value > 0 ? 0.75 : 0)} ${ROUND}`}
                strokeDashoffset={-(starts[place] ?? 0) * ROUND}
                opacity={focused === null || focused === place ? 1 : 0.35}
                onPointerEnter={() => setFocused(place)}
                onPointerLeave={() => setFocused(null)}
              />
            ))}
          </g>
          <text x={80} y={76} textAnchor="middle" fill="var(--ink-2)" fontSize={9.5}>
            {shown ? (shown.label.length > 14 ? `${shown.label.slice(0, 13)}…` : shown.label) : '전체'}
          </text>
          <text x={80} y={92} textAnchor="middle" fill="var(--ink)" fontSize={14} fontWeight={600}>
            {shown ? percent(shown.value, total) : formatNumber(Number(total.toFixed(2)), {unit: unit === '%' ? unit : undefined})}
          </text>
        </svg>
        <table className="min-w-0 text-[13px]">
          <tbody>
            {slices.map((slice, place) => (
              <tr key={slice.label} onPointerEnter={() => setFocused(place)} onPointerLeave={() => setFocused(null)}>
                <th scope="row" className="py-1 pr-6 text-left font-normal">
                  <span className="mr-2 inline-block size-2 rounded-[3px]" style={{background: color(place)}} />
                  {slice.label}
                </th>
                <td className="py-1 pr-5 text-right tabular-nums">{formatNumber(slice.value, {unit})}</td>
                {unit === '%' ? null : (
                  <td className="py-1 text-right text-muted-foreground tabular-nums">{percent(slice.value, total)}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
