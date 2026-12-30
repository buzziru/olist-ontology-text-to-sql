import type {ReactNode} from 'react';
import {headOf} from './format';
import {SaveSvg} from './save-svg';

/** 차트의 머리. 위쪽 선, 제목, 단위와 설명, 범례를 차례로 놓는다. `children`은 범례다. */
export function ChartHead({title, unit = '', subtitle = '', saved = true, children}: {
  title: string; unit?: string; subtitle?: string; saved?: boolean; children?: ReactNode;
}) {
  const head = headOf(title, unit);
  const told = [head.unit && `단위: ${head.unit}`, subtitle].filter(Boolean).join(' · ');
  return (
    <figcaption className="flex min-w-0 flex-col gap-1">
      <div className="mb-2 h-0.5 w-full bg-foreground" />
      <div className="flex min-w-0 items-start justify-between gap-3">
        <span className="min-w-0 text-[16px] leading-snug font-bold tracking-tight wrap-anywhere text-foreground">{head.title}</span>
        {saved ? <SaveSvg name={title} /> : null}
      </div>
      {told ? <span className="text-[13px] leading-snug text-muted-foreground">{told}</span> : null}
      {children ? <div className="mt-1.5">{children}</div> : null}
    </figcaption>
  );
}
