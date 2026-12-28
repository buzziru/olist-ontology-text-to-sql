const LOCALE = 'ko-KR';
const NUMBER = new Intl.NumberFormat(LOCALE, {maximumFractionDigits: 2});
const FIXED = new Intl.NumberFormat(LOCALE, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const COMPACT = new Intl.NumberFormat(LOCALE, {notation: 'compact', maximumFractionDigits: 1});

/** `fixed`면 소수 둘째 자리까지 맞춰 적는다. */
export function formatNumber(value: unknown, {fixed = false, unit = ''} = {}): string {
  if (value === null || value === undefined) return '-';
  if (typeof value !== 'number') return String(value);
  return `${(fixed ? FIXED : NUMBER).format(value)}${unit}`;
}

export const formatTick = (value: number): string => (Math.abs(value) >= 1000 ? COMPACT : NUMBER).format(value);

export const hasFraction = (values: readonly unknown[]): boolean =>
  values.some(value => typeof value === 'number' && !Number.isInteger(value));
