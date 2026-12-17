import test from 'node:test';
import assert from 'node:assert/strict';
import { permittedHash, primaryRoute } from './app-navigation.js';
import { businessPeriod, businessSummary } from './executive-report.js';

const admin = { role: 'admin', terminals: ['cua_lo', 'ben_thuy'] };
const viewer = { ...admin, role: 'viewer' };
const reader = { ...viewer, business_reader: true };
const today = '2026-03-16';
const filters = { terminal: 'all', production_scope: 'nghe_tinh', start_date: '2026-02-01', end_date: '2026-02-28' };
const feb = businessPeriod(reader, filters, today);
const current = businessPeriod(admin, { ...filters, start_date: '2026-03-01', end_date: today }, today);
const ytd = businessPeriod(admin, { ...filters, start_date: '2026-01-01', end_date: today }, today);

function snapshot() {
  return {
    report: { year: 2026, asOf: '14:01 ngày 16/03/2026',
      months: [100, -30, 0].map((net, i) => ({ month: i + 1,
        posted: { net, byCode: {}, audit: { goods: { '': { net: 5, lines: 2 } } } },
        issued: { net: 200 },
      })),
    },
    adjustments: [{ month: 2, status: 'approved', net: 60, vat: 1 }],
  };
}

test('navigation highlights the correct group only after applying access rules', () => {
  for (const hash of ['#voyages', '#cargo', '#customers', '#data-quality']) {
    assert.equal(primaryRoute(permittedHash(hash, viewer)), '#production');
  }
  assert.equal(primaryRoute(permittedHash('#api-inspector', viewer)), '#overview');
  assert.equal(primaryRoute(permittedHash('#api-inspector', admin)), '#admin');
  assert.equal(primaryRoute(permittedHash('#business', reader)), '#business');
});

test('no Bravo request for unassigned readers or users restricted to one terminal', () => {
  for (const u of [viewer, { ...reader, terminals: ['cua_lo'] }, { ...admin, terminals: ['ben_thuy'] }]) {
    assert.equal(businessPeriod(u, filters, today), null);
  }
  assert.equal(feb.month, 2);
  assert.equal(current.month, 3);
  assert.equal(ytd.month, null);
});

test('company revenue cannot be attributed to a terminal, berth or arbitrary date interval', () => {
  for (const sub of [
    { terminal: 'ben_thuy' }, { production_scope: 'vietsun' }, { start_date: '2026-02-03' },
    { end_date: '2026-02-11' }, { end_date: today }, { end_date: '2026-03-31' },
    { start_date: '2025-01-01' },
  ]) {
    assert.ok(businessPeriod(admin, { ...filters, ...sub }, today).reason);
  }
});

test('summary keeps posted revenue separate from adjustments, retaining negative, zero and unclassified lines', () => {
  const input = snapshot();
  const detail = businessSummary(input, feb);
  assert.equal(detail.net, -30);
  assert.equal(detail.missing, 5);
  assert.equal(detail.missingLines, 2);
  assert.equal(businessSummary(input, current).net, 0);
  assert.equal(businessSummary(input, ytd).net, 70);
  assert.deepEqual(detail.trend.map(m => m.partial), [false, false, true]);
  assert.ok(businessSummary({ ...input, refresh_status: 'failed' }, feb).stale);
});

test('missing, incomplete and out-of-date periods never substitute other months', () => {
  const input = snapshot();
  input.report.asOf = '16:00 ngày 15/03/2026';
  assert.equal(businessSummary(input, current), null);
  assert.equal(businessSummary(input, ytd), null);
  assert.equal(businessSummary(input, feb).net, -30);
  input.report.months.splice(1, 1);
  input.report.asOf = '14:01 ngày 16/03/2026';
  assert.equal(businessSummary(input, feb), null);
  assert.equal(businessSummary(input, ytd), null);
  assert.equal(businessSummary(input, { ...feb, year: 2025 }), null);
  assert.equal(businessSummary(null, feb), null);
  input.report.months[1].posted.net = null;
  assert.equal(businessSummary(input, current), null);
});
