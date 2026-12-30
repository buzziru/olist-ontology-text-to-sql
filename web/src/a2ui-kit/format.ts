const LOCALE = 'ko-KR';
const NUMBER = new Intl.NumberFormat(LOCALE, {maximumFractionDigits: 2});
const FIXED = new Intl.NumberFormat(LOCALE, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const SMALL = new Intl.NumberFormat(LOCALE, {maximumSignificantDigits: 2});
const COMPACT = new Intl.NumberFormat(LOCALE, {notation: 'compact', maximumFractionDigits: 1});

/** 소수 둘째 자리까지 적고 `fixed`면 자리를 맞춘다. 반올림하면 0이 되는 값은 유효숫자 두 자리로 적는다. */
export function formatNumber(value: unknown, {fixed = false, unit = ''} = {}): string {
  if (value === null || value === undefined) return '-';
  if (typeof value !== 'number') return String(value);
  if (value !== 0 && Math.abs(value) < 0.005) return `${SMALL.format(value)}${unit}`;
  return `${(fixed ? FIXED : NUMBER).format(value)}${unit}`;
}

export const formatTick = (value: number): string => Math.abs(value) >= 1000 ? COMPACT.format(value) : formatNumber(value);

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

/** 제목 끝에 괄호로 적은 단위를 떼어 낸다. */
export function withoutUnit(title: string, unit: string): string {
  const end = ` (${unit})`;
  return unit && title.endsWith(end) ? title.slice(0, -end.length) : title;
}

/** 막대 끝에 적을 값의 꼴. 한 차트의 값은 자릿수를 맞추고, 다른 값이 같게 적히면 소수 둘째 자리(모두 0.1보다 작으면
 * 넷째 자리)까지 늘린다. 반올림하면 0이 되는 값은 유효숫자 두 자리로 적는다. */
export function labelsOf(values: readonly (number | null)[], unit: string): (value: number) => string {
  const shown = values.filter(value => value !== null);
  const sign = unit === '%' ? '%' : '';
  const highest = Math.max(0, ...shown.map(Math.abs));
  const fewest = highest >= 1000 || !hasFraction(shown) ? 0 : unit === '%' && highest >= 1 ? 1 : 2;
  const most = highest < 0.1 ? 4 : 2;
  const written = (value: number, digits: number) => {
    const isLost = value !== 0 && Math.abs(value) < 0.5 / 10 ** digits;
    const format = new Intl.NumberFormat(LOCALE, {minimumFractionDigits: digits, maximumFractionDigits: digits});
    return `${(isLost ? SMALL : format).format(value)}${sign}`;
  };
  const kinds = (digits: number) => new Set(shown.map(value => written(value, digits))).size;
  let digits = fewest;
  while (digits < most && kinds(digits) < kinds(most)) digits += 1;
  return value => written(value, digits);
}

/** 막대 끝에 값을 적을 자리를 남긴 축의 범위. `room`은 축의 길이에서 글자가 차지하는 몫이다. */
export function roomFor(values: readonly (number | null)[], room: number): [number, number] {
  const low = Math.min(0, ...values.map(value => value ?? 0));
  const high = Math.max(0, ...values.map(value => value ?? 0));
  if (low === high) return [0, 1];
  const sides = Number(low < 0) + Number(high > 0);
  const extra = ((high - low) / (1 - room * sides)) * room;
  return [low < 0 ? low - extra : 0, high > 0 ? high + extra : 0];
}
