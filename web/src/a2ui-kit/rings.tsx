'use client';

import {ChartHead} from './chart-head';
import {shortName} from './charts';
import {formatNumber, labelsOf} from './format';

const RADIUS = 38;
const WIDTH = 10;

type Ring = {x: string; ratio: number; parts: (number | null)[]};

/** 항목마다 비율(%)만큼 채운 고리. `parts`는 부분과 전체이고, 비어 있으면 비율만 보인다. */
export function Rings({title, subtitle, unit, data}: {title: string; subtitle: string; unit: string; data: Ring[]}) {
  const written = labelsOf(data.map(ring => ring.ratio), '%');
  return (
    <figure className="a2-chart a2-enter flex w-full min-w-0 flex-col gap-3 bg-(--a2-surface)">
      <ChartHead title={title} unit={unit} subtitle={subtitle} />
      <div className="grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-x-4 gap-y-5">
        {data.map(ring => (
          <div key={ring.x} className="flex min-w-0 flex-col items-center gap-0.5 text-center">
            <svg viewBox="0 0 92 92" className="mb-1.5 size-[104px]" role="img" aria-label={`${ring.x} ${written(ring.ratio)}`}>
              <circle cx={46} cy={46} r={RADIUS} fill="none" stroke="var(--a2-chart-grid)" strokeWidth={WIDTH} />
              <circle cx={46} cy={46} r={RADIUS} fill="none" stroke="var(--ts-chart-1)" strokeWidth={WIDTH}
                strokeDasharray={`${(ring.ratio / 100) * 2 * Math.PI * RADIUS} ${2 * Math.PI * RADIUS}`} transform="rotate(-90 46 46)" />
              <text x={46} y={52} textAnchor="middle" fontSize={17} fontWeight={700} fill="var(--a2-chart-fg)">{written(ring.ratio)}</text>
            </svg>
            <span className="text-[13px] font-semibold text-foreground" title={ring.x}>{shortName(ring.x)}</span>
            {ring.parts.length > 0 ? (
              <span className="text-[13px] text-muted-foreground tabular-nums">
                {ring.parts.map(part => formatNumber(part)).join(' / ')}
              </span>
            ) : null}
          </div>
        ))}
      </div>
    </figure>
  );
}
