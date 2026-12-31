'use client';

import {useId} from 'react';
import {ChartHead} from './chart-head';
import {MEAN, type Mean, MeanLabel, shortName, useWidth, widthOf} from './charts';
import {formatNumber, labelsOf} from './format';

const star = (left: number) => `M${left + 9} 1.6l2.3 4.7 5.1.7-3.7 3.6.9 5.1L${left + 9} 13.3l-4.6 2.4.9-5.1L${left + 1.6} 7l5.1-.7z`;
const STEP = 18;
const ROW = 30;
const DOT = 5.5;

/** 채운 폭. 별 사이의 빈 곳은 세지 않는다. */
const filled = (score: number) => Math.floor(score) * STEP + 1.6 + (score % 1) * 14.8;

type Rated = {x: string; values: (number | null)[]};

/** 만점이 있는 점수. 별은 만점에서의 수준을, `low`부터 `high`까지의 축에 놓은 점은 차이를 보인다.
 * `mean`은 모든 행과 견줄 점수라 세로선으로 긋는다. 점수가 둘이면 `base`번째가 견줄 기준이라 옅게 놓고, 별은 다른 쪽의 점수다. */
export function Ratings({title, subtitle, unit, full, low, high, series, base, data, mean}: {
  title: string; subtitle: string; unit: string; full: number; low: number; high: number;
  series: string[]; base: number | null; data: Rated[]; mean?: Mean;
}) {
  const [ref, width] = useWidth();
  const id = useId();
  const allStars = Array.from({length: full}, (_, i) => star(i * STEP)).join('');
  const main = base === 0 ? 1 : 0;
  const order = base === null ? [0] : [base, main];
  const written = labelsOf(data.flatMap(row => row.values), unit);
  const told = (value: number | null | undefined) => (value == null ? '-' : written(value));
  const label = (row: Rated) => [main, ...(base === null ? [] : [base])].map(at => told(row.values[at])).join(' / ');
  const names = Math.max(...data.map(row => widthOf(shortName(row.x)))) + 10;
  const values = Math.max(...data.map(row => widthOf(label(row)))) + 12;
  const isNarrow = width < 520;
  const height = isNarrow ? ROW + 20 : ROW;
  const stars = isNarrow ? 0 : names;
  const from = stars + full * STEP + 18;
  const to = width - values - DOT;
  const at = (score: number) => from + ((score - low) / (high - low)) * (to - from);
  const color = (place: number) => (place === base ? 'var(--a2-chart-pale)' : 'var(--ts-chart-1)');
  return (
    <figure className="a2-chart a2-enter flex w-full min-w-0 flex-col gap-3 bg-(--a2-surface)">
      <ChartHead title={title} unit={unit} subtitle={subtitle}>
        {mean ? <MeanLabel mean={mean} unit={unit} /> : base === null ? null : (
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[13px] text-muted-foreground">
            {series.map((name, place) => (
              <span key={name} className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{background: color(place)}} />
                {name}
              </span>
            ))}
          </div>
        )}
      </ChartHead>
      <div ref={ref} className="min-w-0">
        {width > 0 ? (
          <svg width={width} height={data.length * height} role="img" aria-label={title} className="block">
            {data.map((row, place) => {
              const middle = place * height + (isNarrow ? 32 : ROW / 2);
              const score = row.values[main];
              return (
                <g key={row.x}>
                  <title>{`${row.x}: ${series.map((name, i) => `${name} ${formatNumber(row.values[i], {unit})}`).join(', ')}`}</title>
                  <text x={isNarrow ? 0 : names - 10} y={isNarrow ? middle - 18 : middle + 4} textAnchor={isNarrow ? 'start' : 'end'}
                    fontSize={12} fill="var(--a2-chart-muted)">{shortName(row.x)}</text>
                  <clipPath id={`${id}-${place}`}>
                    <rect width={score == null ? 0 : filled(score)} height={STEP} />
                  </clipPath>
                  <g transform={`translate(${stars} ${middle - STEP / 2})`}>
                    <path d={allStars} fill="var(--a2-chart-grid)" />
                    <path d={allStars} fill="var(--a2-star)" clipPath={`url(#${id}-${place})`} />
                  </g>
                  <line x1={from} x2={to} y1={middle} y2={middle} stroke="var(--a2-chart-grid)" />
                  {order.map(i => {
                    const value = row.values[i];
                    return value == null ? null : <circle key={i} cx={at(value)} cy={middle} r={DOT} fill={color(i)} />;
                  })}
                  <text x={width} y={middle + 4} textAnchor="end" fontSize={12} fontWeight={600} fill="var(--a2-chart-fg)">{label(row)}</text>
                </g>
              );
            })}
            {mean && (
              <line x1={at(mean.value)} x2={at(mean.value)} y1={0} y2={data.length * height} stroke={MEAN} strokeWidth={1.75} strokeDasharray="6 4" />
            )}
          </svg>
        ) : null}
      </div>
    </figure>
  );
}
