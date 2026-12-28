type Cell = unknown;

/** 엑셀이 글자 값을 수식으로 실행하지 않도록 앞에 작은따옴표를 붙인다. 수는 그대로 둔다. */
function field(value: Cell): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') return String(value);
  const text = String(value);
  const safe = /^\s*[=+\-@\t\r]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text) ? `'${text}` : text;
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

type Shown = Record<string, Cell>;

/** 제목 행, 서버가 보낸 순서대로의 모든 행, 합계 행. */
export function resultOf(columns: {key: string; label: string}[], rows: Shown[], total: Shown | null): Cell[][] {
  const last = total ? [columns.map(({key}, place) => total[key] ?? (place === 0 ? '합계' : null))] : [];
  return [columns.map(({label}) => label), ...rows.map(row => columns.map(({key}) => row[key])), ...last];
}

/** 맨 앞의 BOM은 엑셀이 한글을 UTF-8로 읽게 한다. */
export function toCsv(rows: Cell[][]): string {
  return `\uFEFF${rows.map(row => row.map(field).join(',')).join('\r\n')}\r\n`;
}
