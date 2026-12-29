import assert from 'node:assert/strict';
import {test} from 'node:test';
import {formatMean, formatNumber, formatWithin} from './format.ts';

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
