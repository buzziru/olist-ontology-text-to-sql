import type {ReactNode} from 'react';
import {formatNumber} from './format';

/** `signed`면 값이 늘거나 준 양이다. 색은 방향만 나타내고 좋고 나쁨을 뜻하지 않는다. */
export function Figure({value, signed, children}: {value: unknown; signed: boolean; children?: ReactNode}) {
  if (!signed || typeof value !== 'number' || value === 0) {
    return (
      <>
        {formatNumber(value)}
        {children}
      </>
    );
  }
  return (
    <span className={value > 0 ? 'text-(--a2-positive)' : 'text-(--a2-negative)'}>
      <span className="mr-1 text-[0.7em]" role="img" aria-label={value > 0 ? '증가' : '감소'}>
        {value > 0 ? '▲' : '▼'}
      </span>
      {formatNumber(Math.abs(value))}
      {children}
    </span>
  );
}
