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

/** 단위까지 적어 `room` 글자를 넘으면 만, 억으로 줄여 적는다. */
export function formatWithin(room: number, value: number, unit: string): string {
  const full = formatNumber(value, {unit});
  return full.length <= room ? full : `${formatTick(value)}${unit}`;
}

/** 소수 첫째 자리까지 적고, 1보다 작은 값은 유효숫자 두 자리로 적는다. */
export function formatMean(value: number, unit: string): string {
  if (Math.abs(value) >= 1) return formatNumber(Number(value.toFixed(1)), {unit});
  return `${value.toLocaleString(LOCALE, {maximumSignificantDigits: 2})}${unit}`;
}

export const hasFraction = (values: readonly unknown[]): boolean =>
  values.some(value => typeof value === 'number' && !Number.isInteger(value));
