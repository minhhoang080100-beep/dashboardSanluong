import assert from 'node:assert/strict';
import test from 'node:test';
import { BERTH_RULE_VERSION } from './production-scope.js';
import { comparisonDates, comparisonMode, csvCell, dashboardCsv, dashboardRequestTimeout, dashboardResourceView, fetchDashboard, filterReviewRows, formatNumber, formatTimestamp, isCurrentDayPeriod, isoWeekValue, presetDates, ratioAvailability, todayInVietnam, validateDashboard, validateFilters, weekDates, withComparison } from './dashboard-data.js';

const filters = { start_date: '2026-09-01', end_date: '2026-09-09', terminal: 'all', production_scope: 'nghe_tinh' };
function fixture() {
  return {
    overview: { total_tonnage: 100, total_measured_tonnage: 90, total_teu: 2, vessel_calls: 1, record_count: 3 },
    cargo: [{ name: 'Hàng tổng hợp', tonnage: 100, value: 100 }],
    history: [{ date: '2026-09', tonnage: 100, teu: 2 }],
    terminals: [{ name: 'Cửa Lò', tonnage: 100, teu: 2 }],
    directions: [{ name: 'Hàng xếp', tonnage: 100, value: 100 }],
    customers: [{ name: '=HYPERLINK("https://example.com")', terminal_name: 'Cửa Lò', volume: 100 }],
    voyages: [{ production_scope: 'nghe_tinh', initial_berth_id: 1, initial_berth_code: 'C1', initial_berth_at: '2026-09-01T07:00:00', berth_assignment_status: 'assigned', terminal_id: 'cua_lo', terminal_name: 'Cửa Lò', voyage_id: '1', vessel_name: 'Tàu kiểm thử', voyage_code: 'TEST-1', arrival_at: null, departure_at: null, first_operation_date: '2026-09-01', last_operation_date: '2026-09-01', tonnage: 100, teu: 2, record_count: 3, cargo_names: ['Hàng tổng hợp'] }],
    meta: { berth_rule_version: BERTH_RULE_VERSION, status: 'ok', generated_at: '2026-09-09T00:00:00Z', filters: { ...filters }, warnings: ['Quy tắc chưa đối soát'], definitions: { tonnage: 'Tấn' } },
  };
}

test('calendar follows Vietnam midnight even if device is elsewhere', () => {
  assert.equal(todayInVietnam(new Date('2026-09-08T17:00:00Z')), '2026-09-09');
  assert.equal(todayInVietnam(new Date('2026-09-08T16:59:59Z')), '2026-09-08');
});

test('refresh keeps a validated same-period snapshot, surfaces failed refresh and clears on filter change', () => {
  const data = fixture();
  for (const status of ['refreshing', 'stale']) {
    const resource = { status, data, key: JSON.stringify(filters), error: 'Source unavailable' };
    const view = dashboardResourceView(resource, filters);
    assert.equal(view.data, data);
    assert.equal(view.status, status);
    assert.equal(view.error, status === 'stale' ? resource.error : '');
    assert.equal(dashboardResourceView(resource, { ...filters, terminal: 'cua_lo' }).data, null);
    assert.equal(dashboardResourceView({ ...resource, data: {} }, filters).status, 'recovering');
  }
});

test('previous month handles year boundary and leap February', () => {
  assert.deepEqual(presetDates('previous', '2026-01-09'), { start_date: '2025-12-01', end_date: '2025-12-31' });
  assert.deepEqual(presetDates('previous', '2024-03-05'), { start_date: '2024-02-01', end_date: '2024-02-29' });
  assert.deepEqual(presetDates('year', '2026-09-09'), { start_date: '2026-01-01', end_date: '2026-09-09' });
});

test('week presets start on Monday, clamp the current week and retain the complete previous week', () => {
  for (const today of ['2026-09-14', '2026-09-18', '2026-09-20']) {
    assert.deepEqual(presetDates('week', today), { start_date: '2026-09-14', end_date: today });
    assert.deepEqual(presetDates('previous-week', today), { start_date: '2026-09-07', end_date: '2026-09-13' });
  }
  assert.deepEqual(presetDates('week', '2021-01-01'), { start_date: '2020-12-28', end_date: '2021-01-01' });
  assert.deepEqual(presetDates('previous-week', '2021-01-01'), { start_date: '2020-12-21', end_date: '2020-12-27' });
  assert.deepEqual(presetDates('previous-week', '2021-01-04'), { start_date: '2020-12-28', end_date: '2021-01-03' });
  assert.equal(presetDates('week', 'invalid'), null);
  assert.equal(presetDates('previous-week', '1900-01-01'), null);
});

test('ISO week values use the week year at December and January boundaries', () => {
  for (const [day, expected] of [
    ['2015-12-31', '2015-W53'], ['2016-01-01', '2015-W53'], ['2016-01-04', '2016-W01'],
    ['2018-12-31', '2019-W01'], ['2021-01-03', '2020-W53'], ['2021-01-04', '2021-W01'],
    ['2024-12-30', '2025-W01'], ['2026-12-31', '2026-W53'], ['2026-09-20', '2026-W38'],
  ]) assert.equal(isoWeekValue(day), expected, day);
  assert.deepEqual(weekDates('2025-W01', '2026-09-18'), { start_date: '2024-12-30', end_date: '2025-01-05' });
  assert.deepEqual(weekDates('2020-W53', '2026-09-18'), { start_date: '2020-12-28', end_date: '2021-01-03' });
  assert.deepEqual(weekDates('2026-W53', '2027-01-04'), { start_date: '2026-12-28', end_date: '2027-01-03' });
});

test('week selection handles leap days without borrowing a day from the device timezone', () => {
  assert.deepEqual(weekDates('2024-W09', '2024-02-29'), { start_date: '2024-02-26', end_date: '2024-02-29' });
  assert.deepEqual(weekDates('2024-W09', '2024-03-04'), { start_date: '2024-02-26', end_date: '2024-03-03' });
  assert.deepEqual(weekDates('2023-W09', '2024-03-04'), { start_date: '2023-02-27', end_date: '2023-03-05' });
  const sunday = todayInVietnam(new Date('2026-09-20T16:59:59Z'));
  const monday = todayInVietnam(new Date('2026-09-20T17:00:00Z'));
  assert.equal(isoWeekValue(sunday), '2026-W38');
  assert.equal(isoWeekValue(monday), '2026-W39');
  assert.deepEqual(presetDates('week', monday), { start_date: '2026-09-21', end_date: '2026-09-21' });
  assert.deepEqual(presetDates('previous-week', monday), { start_date: '2026-09-14', end_date: '2026-09-20' });
});

test('week selection rejects invalid or future weeks, including nonexistent week 53', () => {
  for (const value of [null, undefined, 202638, {}, '', '2026-W00', '2026-W54', '2026-W3', '2026-w38',
    '2026-W38 ', '2021-W53', '2025-W53', '1899-W52', '10000-W01', '2026-W39', '2027-W01']) {
    assert.equal(weekDates(value, '2026-09-18'), null, String(value));
  }
  for (const day of [null, 20260918, {}, '', '2023-02-29', '1900-02-29', '2026-09-31',
    '2026-9-18', '2026-09-18T00:00:00Z', '1899-12-31', '10000-01-01']) {
    assert.equal(isoWeekValue(day), '', String(day));
    assert.equal(weekDates('2026-W38', day), null, String(day));
  }
  assert.equal(weekDates('2020-W53', '2020-12-27'), null);
  assert.deepEqual(weekDates('2020-W53', '2020-12-28'), { start_date: '2020-12-28', end_date: '2020-12-28' });
});

test('week periods respect supported calendar bounds and existing scoped report validation', () => {
  assert.equal(isoWeekValue('1900-01-01'), '1900-W01');
  assert.deepEqual(weekDates('1900-W01', '2026-09-18'), { start_date: '1900-01-01', end_date: '1900-01-07' });
  assert.deepEqual(weekDates('9999-W52', '9999-12-31'), { start_date: '9999-12-27', end_date: '9999-12-31' });
  for (const production_scope of ['nghe_tinh', 'vietsun', 'unclassified']) {
    const period = weekDates('2026-W38', '2026-09-18');
    assert.deepEqual(Object.keys(period).sort(), ['end_date', 'start_date']);
    assert.equal(validateFilters({ ...filters, ...period, terminal: 'cua_lo', production_scope }, '2026-09-18'), '');
  }
});

test('invalid, reversed, future and overlong ranges are rejected before fetch', () => {
  const validate = (overrides) => validateFilters({ ...filters, ...overrides }, '2026-09-09');
  assert.equal(validate({}), '');
  assert.ok(validate({ start_date: '2026-02-30' }));
  assert.ok(validate({ start_date: '' }));
  assert.ok(validate({ start_date: '2026-09-09', end_date: '2026-09-08' }));
  assert.ok(validate({ end_date: '2026-09-10' }));
  assert.ok(validate({ start_date: '2025-09-08' }));
  assert.equal(validate({ start_date: '2025-09-09' }), '');
  assert.ok(validate({ terminal: 'invalid' }));
});

test('zero and unknown numbers stay distinct; timestamps honor source timezone', () => {
  assert.equal(formatNumber(0), '0');
  assert.equal(formatNumber(null), '—');
  assert.equal(formatNumber(NaN), '—');
  assert.equal(formatTimestamp('2026-09-09T07:00:00'), formatTimestamp('2026-09-09T00:00:00Z'));
  assert.equal(formatTimestamp(null), 'Chưa có dữ liệu');
  assert.equal(formatTimestamp('broken'), 'Chưa xác định');
  assert.equal(formatTimestamp({ date: '2026-09-09' }), 'Chưa xác định');
  assert.equal(formatTimestamp(42), 'Chưa xác định');
});

test('quantity display preserves three decimals, small values and signed adjustments', () => {
  assert.equal(formatNumber(100.499), '100,499');
  assert.equal(formatNumber(0.04), '0,04');
  assert.equal(formatNumber(-0.04), '-0,04');
  assert.equal(formatNumber(21.1), '21,1');
  assert.equal(formatNumber(12, 0), '12');
});

test('ratio graphics are unavailable for signed, missing or inconsistent inputs', () => {
  assert.equal(ratioAvailability([120, -20], 100).available, false);
  assert.match(ratioAvailability([120, -20], 100).reason, /điều chỉnh/);
  assert.equal(ratioAvailability([80, 20], 100, true).available, false);
  for (const [values, total] of [[[0], 0], [[0], null], [[1], -1], [[120], 100], [[null], 100]]) assert.equal(ratioAvailability(values, total).available, false);
  assert.equal(ratioAvailability([80, 20], 100).available, true);
});

test('current day is provisional only when inside the selected period', () => {
  assert.equal(isCurrentDayPeriod(filters, '2026-09-09'), true);
  assert.equal(isCurrentDayPeriod(filters, '2026-09-10'), false);
  assert.equal(isCurrentDayPeriod({ start_date: '2026-09-10', end_date: '2026-09-09' }, '2026-09-09'), false);
});

test('valid and truly empty responses are accepted', () => {
  assert.equal(validateDashboard(fixture(), filters).overview.total_tonnage, 100);
  const empty = fixture();
  empty.overview = { total_tonnage: 0, total_teu: 0, vessel_calls: 0, record_count: 0 };
  empty.meta.status = 'empty';
  empty.voyages = [];
  for (const key of ['cargo', 'history', 'terminals', 'directions', 'customers']) empty[key] = [];
  assert.equal(validateDashboard(empty, filters).meta.status, 'empty');
});

test('daily history validates and exports with exact operation date', () => {
  const data = fixture();
  data.daily_history = [{ date: '2026-09-09', tonnage: 100, teu: 2 }];
  assert.equal(validateDashboard(data, filters).daily_history.length, 1);
  assert.ok(dashboardCsv(data).includes('SẢN LƯỢNG THEO NGÀY'));
  data.daily_history[0].tonnage = null;
  assert.equal(validateDashboard(data, filters).daily_history[0].tonnage, null);
  data.daily_history[0].tonnage = '100';
  assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
  data.daily_history = {};
  assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
});

test('unavailable metrics remain null and native-unit totals remain separate', () => {
  const data = fixture();
  data.overview.total_tonnage = null;
  data.overview.tonnage_status = 'unavailable';
  data.cargo[0].tonnage = null;
  data.cargo[0].value = null;
  data.native_units = [{ terminal_id: 'ben_thuy', terminal_name: 'Bến Thủy', unit_code: 'M3', unit_name: 'Mét khối', value: 42.123, record_count: 2, known_value_rows: 2, status: 'ready' }];
  assert.equal(validateDashboard(data, filters).overview.total_tonnage, null);
  const csv = dashboardCsv(data);
  assert.ok(csv.includes('SẢN LƯỢNG CHƯA CỘNG VÀO TẤN'));
  assert.ok(csv.includes('"M3","Mét khối","42.123"'));
  data.overview.tonnage_status = 'ready';
  assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
});

test('reject a wrong filter response instead of displaying mismatched report', () => {
  const wrong = fixture();
  wrong.meta.filters.terminal = 'ben_thuy';
  assert.throws(() => validateDashboard(wrong, filters), /cấu trúc/);
});

test('comparison windows map calendar endpoints including leap day without pulling gap dates', () => {
  assert.deepEqual(comparisonDates(filters), { start_date: '2026-08-23', end_date: '2026-08-31' });
  for (const [start_date, end_date, expected] of [
    ['2026-09-01', '2026-09-09', ['2025-09-01', '2025-09-09']],
    ['2024-02-01', '2024-02-29', ['2023-02-01', '2023-02-28']],
    ['2024-02-29', '2024-02-29', ['2023-02-28', '2023-02-28']],
    ['2025-02-01', '2025-02-28', ['2024-02-01', '2024-02-28']],
    ['2025-12-29', '2026-01-04', ['2024-12-29', '2025-01-04']],
    ['1900-01-01', '1900-01-01', ['1899-01-01', '1899-01-01']],
  ]) assert.deepEqual(comparisonDates({ start_date, end_date, comparison: 'previous_year' }), { start_date: expected[0], end_date: expected[1] });
  for (const comparison of ['invalid', '', null, true, {}]) assert.ok(validateFilters({ ...filters, comparison }, '2026-09-09'));
  assert.equal(comparisonDates({ ...filters, start_date: '2026-02-30' }), null);
  assert.equal(comparisonDates({ ...filters, comparison: 'invalid' }), null);
  assert.equal(comparisonMode(filters), 'previous_period');
  const annual = withComparison(filters, 'previous_year');
  assert.equal(annual.comparison, 'previous_year');
  assert.deepEqual(withComparison(annual, 'previous_period'), filters);
  assert.equal(Object.hasOwn(filters, 'comparison'), false);
});

test('prior year responses must echo the selected mode and exact comparison window; stale other modes stay hidden', () => {
  const selected = { ...filters, comparison: 'previous_year' };
  const data = fixture();
  assert.throws(() => validateDashboard(data, selected), /cấu trúc/);
  data.meta.filters = selected;
  assert.throws(() => validateDashboard(data, selected), /cấu trúc/);
  data.meta.previous_period = { ...comparisonDates(selected), mode: 'previous_year', label: 'Cùng ngày/tháng năm trước' };
  assert.equal(validateDashboard(data, selected), data);
  assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
  for (const changes of [{ mode: 'previous_period' }, { mode: undefined }, { start_date: '2025-08-31' }, { end_date: '2025-09-10' }]) {
    assert.throws(() => validateDashboard({ ...data, meta: { ...data.meta, previous_period: { ...data.meta.previous_period, ...changes } } }, selected), /cấu trúc/);
  }
  assert.equal(dashboardResourceView({ status: 'stale', data: fixture(), key: JSON.stringify(selected) }, selected).status, 'recovering');
  const csv = dashboardCsv(data);
  assert.ok(csv.includes('"Kỳ so sánh","Cùng kỳ năm trước","Từ ngày","2025-09-01","Đến ngày","2025-09-09"'));
  assert.ok(csv.includes('Cùng ngày/tháng năm trước'));
  assert.equal(validateDashboard(fixture(), { ...filters, comparison: 'previous_period' }).overview.total_tonnage, 100);
});

test('dashboard request sends the selected comparison to the backend', async () => {
  const selected = withComparison(filters, 'previous_year');
  const data = fixture();
  data.meta.filters = selected;
  data.meta.previous_period = { ...comparisonDates(selected), mode: 'previous_year', label: 'Cùng ngày/tháng năm trước' };
  let requestUrl;
  const result = await fetchDashboard(selected, { fetcher: async (url) => {
    requestUrl = new URL(url, 'https://example.test');
    return { ok: true, json: async () => data };
  } });
  assert.equal(result, data);
  assert.equal(requestUrl.searchParams.get('comparison'), 'previous_year');
});

test('dashboard timeout stays 45 seconds for 92 days and allows 90 seconds for valid 93–366 day periods', () => {
  const timeout = (start_date, end_date) => dashboardRequestTimeout({ ...filters, start_date, end_date });
  assert.equal(timeout('2026-07-01', '2026-09-30'), 45000);
  assert.equal(timeout('2026-07-01', '2026-10-01'), 90000);
  assert.equal(timeout('2024-01-01', '2024-12-31'), 90000);
  assert.equal(timeout('2026-01-01', '2026-12-31'), 90000);
  assert.equal(timeout('2026-09-17', '2026-09-17'), 45000);
  assert.equal(timeout('2024-01-01', '2025-01-01'), 45000);
  assert.equal(timeout('2026-09-17', '2026-09-16'), 45000);
  for (const value of [null, undefined, {}, { start_date: '2026-02-30', end_date: '2026-12-31' },
    { start_date: '2026-01-01', end_date: '2026-09-31' }, { start_date: '2026-01-01', end_date: 'invalid' },
    { start_date: '2026-01-01T00:00:00Z', end_date: '2026-12-31' }, { start_date: 20260101, end_date: '2026-12-31' }]) {
    assert.equal(dashboardRequestTimeout(value), 45000);
  }
});

test('quarter presets use full past quarters and clamp only the current quarter to Vietnam today', () => {
  const today = '2026-09-17';
  assert.deepEqual(presetDates('quarter-1', today), { start_date: '2026-01-01', end_date: '2026-03-31' });
  assert.deepEqual(presetDates('quarter-2', today), { start_date: '2026-04-01', end_date: '2026-06-30' });
  assert.deepEqual(presetDates('quarter-3', today), { start_date: '2026-07-01', end_date: today });
  assert.equal(presetDates('quarter-4', today), null);
  assert.deepEqual(presetDates('quarter-4', today, 2025), { start_date: '2025-10-01', end_date: '2025-12-31' });
  assert.deepEqual(presetDates('quarter-1', '2024-03-31'), { start_date: '2024-01-01', end_date: '2024-03-31' });
  const newYear = todayInVietnam(new Date('2025-12-31T17:00:00Z'));
  assert.deepEqual(presetDates('quarter-1', newYear), { start_date: '2026-01-01', end_date: '2026-01-01' });
  for (const [preset, year] of [['quarter-2', 2026], ['quarter-0', 2025], ['quarter-5', 2025], ['quarter-1', 1999], ['quarter-1', 2100], ['quarter-1', 'invalid']]) assert.equal(presetDates(preset, newYear, year), null);
  const scoped = { ...filters, ...presetDates('quarter-2', today), production_scope: 'vietsun', terminal: 'cua_lo' };
  assert.equal(validateFilters(scoped, today), '');
  assert.equal(scoped.production_scope, 'vietsun');
  assert.equal(scoped.terminal, 'cua_lo');
});

test('production scope and initial berth version must match even when dates and terminal agree', () => {
  for (const mutate of [
    (data) => { delete data.meta.filters.production_scope; },
    (data) => { data.meta.filters.production_scope = 'vietsun'; },
    (data) => { delete data.meta.berth_rule_version; },
    (data) => { data.meta.berth_rule_version = 'operation-berth-v0'; },
    (data) => { data.meta.berth_rule_version = 'initial-berth-v1'; },
    (data) => { data.voyages[0].production_scope = 'vietsun'; },
    (data) => { delete data.voyages[0].production_scope; },
  ]) {
    const data = fixture(); mutate(data);
    assert.throws(() => validateDashboard(data, filters));
    assert.equal(dashboardResourceView({ status: 'stale', key: JSON.stringify(filters), data }, filters).data, null);
  }
  const old = { status: 'success', key: JSON.stringify(filters), data: fixture() };
  assert.equal(dashboardResourceView(old, { ...filters, production_scope: 'vietsun' }).status, 'loading');
});

test('pending berth counts remain separate in exports and reject malformed values', () => {
  const data = fixture();
  data.meta.unclassified_rows = 3;
  assert.match(dashboardCsv(validateDashboard(data, filters)), /"Phiếu chưa xác định cầu ngoài báo cáo","3","Phiếu"/);
  for (const count of ['3', 4.5, null, -1]) {
    data.meta.unclassified_rows = count;
    assert.throws(() => validateDashboard(data, filters));
  }
});

test('Vietsun and unclassified scope requests accept only the selected scoped response', async () => {
  for (const scope of ['vietsun', 'unclassified']) {
    const selected = { ...filters, production_scope: scope };
    const data = fixture();
    data.meta.filters = selected;
    data.voyages[0].production_scope = scope;
    let request;
    await fetchDashboard(selected, { fetcher: async (url) => { request = url; return { ok: true, json: async () => data }; } });
    assert.equal(new URL(request, 'http://localhost').searchParams.get('production_scope'), scope);
  }
  assert.ok(validateFilters({ ...filters, production_scope: 'all' }, '2026-09-09'));
  assert.ok(validateFilters({ ...filters, production_scope: undefined }, '2026-09-09'));
});

test('CSV includes selected production scope and original berth evidence without altering totals', () => {
  const data = fixture();
  data.meta.filters.production_scope = data.voyages[0].production_scope = 'vietsun';
  Object.assign(data.voyages[0], { initial_berth_id: 13, initial_berth_code: 'C5', initial_berth_at: '2026-08-31T07:00:00' });
  const csv = dashboardCsv(data);
  assert.ok(csv.includes('"Cầu 5","Mã phạm vi","vietsun"'));
  assert.ok(csv.includes('"13","C5","2026-08-31T07:00:00","assigned"'));
  assert.ok(csv.includes(BERTH_RULE_VERSION));
  assert.equal(data.overview.total_tonnage, 100);
});

test('malformed numbers, collections and renderable metadata fail visibly', () => {
  for (const mutate of [
    (data) => { data.overview = null; },
    (data) => { data.overview.total_tonnage = '100'; },
    (data) => { data.cargo = null; },
    (data) => { data.history[0].teu = Infinity; },
    (data) => { data.meta.warnings = [null]; },
    (data) => { data.meta.sources = [null]; },
    (data) => { data.meta.definitions = { tonnage: {} }; },
    (data) => { data.meta.generated_at = {}; },
    (data) => { data.meta.sources = [{ name: 'Cửa Lò', latest_operation_at: {} }]; },
    (data) => { data.meta.previous_period = { label: {} }; },
    (data) => { data.customers[0].terminal_name = {}; },
  ]) {
    const data = fixture();
    mutate(data);
    assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
  }
});

test('fetch sends one complete filter set and passes cancellation signal', async () => {
  const controller = new AbortController();
  let requested;
  const fetcher = async (url, options) => {
    requested = { url, options };
    return { ok: true, json: async () => fixture() };
  };
  await fetchDashboard(filters, { fetcher, signal: controller.signal, baseUrl: '/api/' });
  assert.equal(requested.url, '/api/dashboard?start_date=2026-09-01&end_date=2026-09-09&terminal=all&production_scope=nghe_tinh');
  assert.equal(requested.options.signal, controller.signal);
});

test('HTTP 503 cannot become empty or fabricated data', async () => {
  await assert.rejects(fetchDashboard(filters, { fetcher: async () => ({ ok: false, status: 503 }) }), /không thể truy vấn/);
});

test('dashboard recovers from a transient 503 with a fresh validated payload', async () => {
  let attempts = 0;
  const data = fixture();
  const result = await fetchDashboard(filters, {
    fetcher: async () => ++attempts === 1
      ? { ok: false, status: 503 }
      : { ok: true, json: async () => data },
  });
  assert.equal(attempts, 2);
  assert.equal(result, data);
});

test('dashboard does not retry malformed JSON or mismatched report data', async () => {
  const wrongPeriod = fixture();
  wrongPeriod.meta.filters.start_date = '2026-08-01';
  for (const json of [async () => { throw new SyntaxError('Invalid JSON'); }, async () => wrongPeriod]) {
    let attempts = 0;
    await assert.rejects(fetchDashboard(filters, {
      fetcher: async () => { attempts += 1; return { ok: true, json }; },
    }));
    assert.equal(attempts, 1);
  }
});

test('retained pre-voyage payload is hidden and requests recovery, never a false empty list', () => {
  const data = fixture();
  delete data.voyages;
  const resource = { key: JSON.stringify(filters), status: 'success', data, error: '' };
  const view = dashboardResourceView(resource, filters);
  assert.equal(view.status, 'recovering');
  assert.equal(view.data, null);
  assert.match(view.error, /chuyến tàu/);
  data.voyages = [];
  assert.equal(dashboardResourceView(resource, filters).status, 'recovering');
  const fresh = fixture();
  assert.equal(dashboardResourceView({ ...resource, data: fresh }, filters).data, fresh);
});

test('recovery ends at an explicit fresh-response error and ignores outdated filter state', async () => {
  const data = fixture();
  delete data.voyages;
  await assert.rejects(fetchDashboard(filters, { fetcher: async () => ({ ok: true, json: async () => data }) }), /chuyến tàu/);
  const failed = dashboardResourceView({ key: JSON.stringify(filters), status: 'error', data: null, error: 'Missing voyages' }, filters);
  assert.equal(failed.status, 'error');
  assert.equal(failed.error, 'Missing voyages');
  assert.equal(failed.data, null);
  assert.equal(dashboardResourceView({ key: 'old filters', status: 'success', data }, filters).status, 'loading');
  const empty = fixture();
  empty.voyages = [];
  empty.overview.vessel_calls = 0;
  assert.equal(dashboardResourceView({ key: JSON.stringify(filters), status: 'success', data: empty }, filters).status, 'success');
});

test('abort propagates to caller and never returns fallback numbers', async () => {
  const controller = new AbortController();
  controller.abort();
  const fetcher = async (_url, { signal }) => { signal.throwIfAborted(); };
  await assert.rejects(fetchDashboard(filters, { fetcher, signal: controller.signal }), { name: 'AbortError' });
});

test('CSV quotes names and neutralizes spreadsheet formulas and leading controls', () => {
  assert.equal(csvCell('Công ty "A", B'), '"Công ty ""A"", B"');
  for (const value of ['=SUM(1,2)', '+1', '-1+2', '@SUM(1)', '  =1+1', '\t=1+1', '\r=1+1']) {
    assert.ok(csvCell(value).startsWith('"\''), value);
  }
  assert.equal(csvCell('Cảng Nghệ Tĩnh'), '"Cảng Nghệ Tĩnh"');
  assert.equal(csvCell(-12.5), '"-12.5"');
});

test('export retains filter context, metric unit, provenance and warnings', () => {
  const csv = dashboardCsv(fixture());
  assert.ok(csv.startsWith('\uFEFF'));
  assert.ok(csv.includes('2026-09-01'));
  assert.ok(csv.includes('Tấn'));
  assert.ok(csv.includes('CHUYẾN TÀU TRONG KỲ'));
  assert.ok(csv.includes('Số dòng tác nghiệp'));
  assert.ok(!csv.includes('Số phiếu'));
  assert.ok(csv.includes('Quy tắc chưa đối soát'));
  assert.ok(csv.includes('"\'=HYPERLINK'));
  assert.ok(csv.includes('Cửa Lò'));
  assert.ok(csv.includes('\r\n'));
});

test('CSV preserves signed amounts and omits invalid share values', () => {
  const data = fixture();
  data.cargo = [{ name: 'positive', tonnage: 120, value: 120 }, { name: 'adjustment', tonnage: -20, value: -20 }];
  data.meta.data_quality = { negative_value_count: 1 };
  const csv = dashboardCsv(data);
  assert.ok(csv.includes('"positive","120",""'));
  assert.ok(csv.includes('"adjustment","-20",""'));
  assert.ok(csv.includes('Không tính tỷ trọng với dữ liệu điều chỉnh.'));
});

function reviewedFixture() {
  const data = fixture();
  const receipt = {
    id: '101', operation_code: 'PN-3', operation_day: '2026-09-02',
    terminal_id: 'ben_thuy', terminal_name: 'Bến Thủy', voyage_id: '999', cargo_name: 'Than',
    quantity: 1, quantity_unit: 'XE', native_weight: 100, unit_code: 'TAN', unit_id: '54',
    tonnage: 100, vessel_dwt: 80, issues: ['over_dwt'],
  };
  data.overview.tonnage_status = 'partial';
  data.overview.teu_status = 'partial';
  data.meta.review = {
    total: 3, truncated: false, over_dwt_tonnage: 100,
    counts: { over_dwt: 1, missing_weight: 1, unknown_size: 1, zero_weight: 1 },
    rows: [
      receipt,
      { ...receipt, terminal_id: 'cua_lo', terminal_name: 'Cửa Lò', voyage_id: null, cargo_name: 'Khác',
        native_weight: null, tonnage: null, quantity_unit: 'CONT', vessel_dwt: null, issues: ['missing_weight', 'unknown_size'] },
      { ...receipt, id: '102', operation_code: null, cargo_name: '=1+1', native_weight: 0, tonnage: 0, issues: ['zero_weight'] },
    ],
  };
  return data;
}

test('review keeps overlapping issues and same receipt numbers across terminals, supports unaccented search', () => {
  const { rows } = validateDashboard(reviewedFixture(), filters).meta.review;
  assert.deepEqual(filterReviewRows(rows, 'over_dwt', ''), [rows[0]]);
  assert.deepEqual(filterReviewRows(rows, 'all', 'PN-3'), [rows[0], rows[1]]);
  assert.deepEqual(filterReviewRows(rows, 'all', 'ben thuy 999'), [rows[0], rows[2]]);
  assert.deepEqual(filterReviewRows(rows, 'unknown_size', 'CUA LO khac'), [rows[1]]);
  assert.deepEqual(filterReviewRows(rows, 'missing_weight', 'PN-3'), [rows[1]]);
  assert.deepEqual(filterReviewRows(rows, 'zero_weight', '102 02/09'), [rows[2]]);
  assert.deepEqual(filterReviewRows(rows, 'zero_weight', 'cua lo'), []);
});

test('review rejects out-of-scope receipts, duplicate source IDs and malformed issue fields', () => {
  for (const mutate of [
    (review) => { review.rows[0].review_note = {}; },
    (review) => { review.rows[0].terminal_id = 'no_terminal'; },
    (review) => { review.rows[0].operation_day = '2026-08-31'; },
    (review) => { review.rows[0].id = '102'; },
    (review) => { review.rows[0].issues = ['unlisted']; },
    (review) => { review.rows[0].issues = ['over_dwt', 'over_dwt']; },
    (review) => { review.rows[0].issues = []; },
    (review) => { review.rows[0].unit_id = {}; },
    (review) => { review.rows[0].vessel_dwt = '80'; },
    (review) => { review.counts.over_dwt = 4; },
    (review) => { review.counts.over_dwt = 2; },
    (review) => { review.over_dwt_tonnage = null; },
    (review) => { review.total = 5; },
  ]) {
    const data = reviewedFixture();
    mutate(data.meta.review);
    assert.throws(() => validateDashboard(data, filters), /cấu trúc/);
  }
  const data = reviewedFixture();
  data.meta.filters.terminal = 'cua_lo';
  assert.throws(() => validateDashboard(data, data.meta.filters), /cấu trúc/);
});

test('partial tonnage shares use only recorded tonnes and signed or unknown shares stay suppressed', () => {
  const data = reviewedFixture();
  const label = 'Tỷ trọng tạm tính trên số tấn đã ghi nhận';
  assert.equal(ratioAvailability([75, 25], 100, false, 'partial').label, label);
  assert.equal(ratioAvailability([75, 25], 100, true, 'partial').available, false);
  assert.equal(ratioAvailability([75, null], 100, false, 'partial').available, false);
  assert.equal(ratioAvailability([75, 25], 100, false, 'unavailable').available, false);
  const csv = dashboardCsv(data);
  assert.equal(csv.split(label).length - 1, 2);
  assert.ok(csv.includes('"Hàng xếp","100","100"'));
  assert.ok(csv.includes('"Tấn của các phiếu vượt DWT đã tính trong tổng","100"'));
  assert.ok(csv.includes('"2026-09-02","Bến Thủy","PN-3","101","999"'));
  assert.ok(csv.includes('"CONT","","TAN","54","","","Có số lượng, trống khối lượng · Chưa rõ cỡ container"'));
  assert.ok(csv.includes('"\'=1+1","1","XE","0","TAN","54","0"'));
  assert.ok(csv.includes('MISBI'));
  assert.ok(!dashboardCsv(fixture()).includes('PHIẾU CẦN ĐỐI CHIẾU'));
});

test('CSV distinguishes source and filter dates, unresolved TEU, native unit IDs and partial review exports', () => {
  const data = reviewedFixture();
  data.meta.review.truncated = true;
  data.meta.review.rows.pop();
  data.meta.incomplete_period = true;
  data.meta.source_read_at = '2026-09-08T13:30:00Z';
  data.meta.sources = [{ name: 'Cửa Lò', latest_operation_at: '2026-09-10T00:00:00', latest_selected_operation_at: '2026-09-02T00:00:00', record_count: 3 }];
  data.meta.metric_coverage = { teu: { container_rows: 5, known_rows: 4, missing_quantity_rows: 1 } };
  data.meta.metric_coverage.tonnage = { empty_container_rows: 15, eligible_rows: 10, known_rows: 9, missing_weight_rows: 1, excluded_native_rows: 2 };
  data.meta.review.rows[0].review_note = 'Đối chiếu phiếu cân.';
  data.native_units = ['44', '45'].map((unit_id) => ({ terminal_id: 'cua_lo', terminal_name: 'Cửa Lò', unit_id, unit_code: 'UNKNOWN', unit_name: 'Chưa xác định', value: null, record_count: 1 }));
  const csv = dashboardCsv(validateDashboard(data, filters));
  assert.ok(csv.includes('"Tổng số phiếu","3","Số phiếu có trong tệp","2"'));
  assert.ok(csv.includes('Danh sách đã rút gọn'));
  assert.ok(csv.includes(formatTimestamp(data.meta.source_read_at)));
  assert.ok(csv.includes('"Cửa Lò","2026-09-10","2026-09-02","3"'));
  assert.ok(csv.includes('"Chưa tính được TEU","1"'));
  assert.ok(csv.includes('"Ô container trống tách riêng","15"'));
  assert.ok(csv.includes('"Đối chiếu phiếu cân."'));
  assert.ok(csv.includes('Kỳ chưa chốt'));
  for (const unit of ['44', '45']) assert.ok(csv.includes(`"Cửa Lò","${unit}","UNKNOWN","Chưa xác định",""`));
});
