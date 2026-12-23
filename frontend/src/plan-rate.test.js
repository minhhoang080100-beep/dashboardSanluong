import test from 'node:test';
import assert from 'node:assert/strict';
import { formatPlanRate, capturedPlanRate, planRate } from './plan-rate.js';

test('alert boundaries and real shortfalls do not round up', () => {
  for (const [amount, display] of [
    [84.999, '84,99%'], [85, '85%'], [94.999, '94,99%'], [95, '95%'],
    [99.999, '99,99%'], [100, '100%'], [100.019, '100,01%'], [null, '—'],
  ]) assert.equal(formatPlanRate(amount), display);
  assert.equal(formatPlanRate(planRate(0.565, 2.825)), '20%');
  assert.equal(formatPlanRate(planRate(999999999999.999, 1000000000000)), '99,99%');
});

test('old snapshots display the ratio of the original captured actual and target', () => {
  const row = Object.freeze({ actual: 299900, target: 300000, completion_percent: 100 });
  assert.equal(formatPlanRate(capturedPlanRate(row)), '99,96%');
  assert.equal(formatPlanRate(capturedPlanRate({ ...row, actual: 300000 })), '100%');
  assert.equal(capturedPlanRate({ ...row, completion_percent: null }), null);
});
