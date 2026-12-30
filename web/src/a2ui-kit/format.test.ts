import assert from 'node:assert/strict';
import {test} from 'node:test';
import {formatMean, formatNumber, formatWithin, labelsOf, roomFor, withoutUnit} from './format.ts';

test('자리에 들어가는 값은 그대로 적는다', () => {
  assert.equal(formatWithin(10, 96478, '건'), '96,478건');
  assert.equal(formatWithin(10, 78.46, '%'), '78.46%');
});

test('자리를 넘는 값은 만, 억으로 줄여 적는다', () => {
  assert.equal(formatWithin(10, 12101094.88, '헤알'), '1210.1만헤알');
  assert.equal(formatWithin(10, 208421.12, '헤알'), '20.8만헤알');
});

test('0이 아닌 값은 0으로 적지 않는다', () => {
  assert.equal(formatNumber(0.0020730114), '0.0021');
  assert.equal(formatNumber(-0.002, {fixed: true, unit: '%'}), '-0.002%');
  assert.equal(formatNumber(0.005), '0.01');
  assert.equal(formatNumber(0, {fixed: true}), '0.00');
});

test('1보다 작은 평균도 0으로 적지 않는다', () => {
  assert.equal(formatMean(8039.8182, '건'), '8,039.8건');
  assert.equal(formatMean(0.0449, '백만 헤알'), '0.045백만 헤알');
  assert.equal(formatMean(0, '건'), '0건');
});

test('제목 끝의 단위만 떼어 낸다', () => {
  assert.equal(withoutUnit('주문 수 (건)', '건'), '주문 수');
  assert.equal(withoutUnit('판매자 수 (판매자 주 기준)', '명'), '판매자 수 (판매자 주 기준)');
  assert.equal(withoutUnit('비율', ''), '비율');
});

test('막대의 값은 차트 안에서 자릿수를 맞춘다', () => {
  const written = (values: (number | null)[], unit: string) => values.map(v => (v === null ? '-' : labelsOf(values, unit)(v)));
  assert.deepEqual(written([2.5, 3.43, 4], '점'), ['2.50', '3.43', '4.00']);
  assert.deepEqual(written([76.93, 2.04, 0.01, 0], '%'), ['76.9%', '2.0%', '0.01%', '0.0%']);
  assert.deepEqual(written([0.51, 0.2], '%'), ['0.51%', '0.20%']);
  assert.deepEqual(written([1234.56, null, 3], '헤알'), ['1,235', '-', '3']);
  assert.deepEqual(written([1200.5, 1.4, 0.6], ''), ['1,200.5', '1.4', '0.6']);
  assert.deepEqual(written([0.012, 0.014], ''), ['0.012', '0.014']);
  assert.deepEqual(written([3.8912, 3.8934], '점'), ['3.89', '3.89']);
  assert.deepEqual(written([5, 5, 2], '건'), ['5', '5', '2']);
});

test('막대 끝에 값을 적을 자리를 남긴다', () => {
  assert.deepEqual(roomFor([80, 40], 0.2), [0, 100]);
  assert.deepEqual(roomFor([-80, null], 0.2), [-100, 0]);
  const [low, high] = roomFor([-30, 30], 0.2);
  assert.ok(low < -30 && high > 30 && Math.abs((high - 30) / (high - low) - 0.2) < 1e-9);
  assert.deepEqual(roomFor([0, null], 0.2), [0, 1]);
});
