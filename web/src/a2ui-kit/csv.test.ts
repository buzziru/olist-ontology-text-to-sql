import assert from 'node:assert/strict';
import {test} from 'node:test';
import {resultOf, toCsv} from './csv.ts';

const lines = (rows: unknown[][]) => toCsv(rows).slice(1).split('\r\n').slice(0, -1);

test('엑셀이 한글을 읽도록 BOM으로 시작한다', () => {
  assert.equal(toCsv([['구매 월']]), '\uFEFF구매 월\r\n');
});

test('수는 쉼표 없이 적고 빈 값은 비운다', () => {
  assert.deepEqual(lines([[1234567.89, -3, 0, null, undefined]]), ['1234567.89,-3,0,,']);
});

test('쉼표, 따옴표, 줄바꿈이 든 글자는 따옴표로 감싼다', () => {
  assert.deepEqual(lines([['a,b', '그 "값"', 'c\nd']]), ['"a,b","그 ""값""","c\nd"']);
});

test('수식으로 읽힐 글자는 글자로 남긴다', () => {
  assert.deepEqual(lines([['=1+1', '+a', '-a', '@a', ' =a', '=a,b']]), ["'=1+1,'+a,'-a,'@a,' =a,\"'=a,b\""]);
  assert.deepEqual(lines([['-12.5', '2017-01']]), ['-12.5,2017-01']);
});

test('화면에 놓인 순서대로 모든 행을 담고 합계를 마지막에 둔다', () => {
  const columns = [{key: 'c0', label: '상태'}, {key: 'c1', label: '주문 수 (건)'}];
  const rows = [{c0: 'delivered', c1: 3}, {c0: 'canceled', c1: null}];
  assert.deepEqual(resultOf(columns, rows, null), [['상태', '주문 수 (건)'], ['delivered', 3], ['canceled', null]]);
  assert.deepEqual(resultOf(columns, rows, {c0: '합계', c1: 3}).at(-1), ['합계', 3]);
});
