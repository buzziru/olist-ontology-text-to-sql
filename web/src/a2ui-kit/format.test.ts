import assert from 'node:assert/strict';
import {test} from 'node:test';
import {formatWithin} from './format.ts';

test('자리에 들어가는 값은 그대로 적는다', () => {
  assert.equal(formatWithin(10, 96478, '건'), '96,478건');
  assert.equal(formatWithin(10, 78.46, '%'), '78.46%');
});

test('자리를 넘는 값은 만, 억으로 줄여 적는다', () => {
  assert.equal(formatWithin(10, 12101094.88, '헤알'), '1210.1만헤알');
  assert.equal(formatWithin(10, 208421.12, '헤알'), '20.8만헤알');
});
