/** 이름에 파일 이름으로 못 쓰는 글자가 있으면 바꾼다. */
export function download(name: string, kind: 'csv' | 'svg', text: string): void {
  const type = kind === 'csv' ? 'text/csv;charset=utf-8' : 'image/svg+xml';
  const url = URL.createObjectURL(new Blob([text], {type}));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${name.replace(/[\\/:*?"<>|]/g, ' ').trim() || '조회 결과'}.${kind}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
