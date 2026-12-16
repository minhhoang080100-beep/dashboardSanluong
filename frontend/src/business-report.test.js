import assert from 'node:assert/strict';
import test from 'node:test';
import { businessCsv, businessTable, formatValue, monthLabel, monthTons, selectReport, signed, workbookPath } from './business-report.js';

function fixture() {
  const jan = {
    month: 1,
    posted: { net: 100, vat: 11, docs: 3, lines: 4, repeatTons: 1,
      audit: { goods: {
        'Đá': { lines: 3, net: 95, vat: 10, tonQty: 2.25 },
        '': { lines: 1, net: 5, vat: 1, tonQty: null },
      } },
      byCode: { '001': { cl: [60, 6] }, '002': { bt: [35, 4] }, '?': { other: [5, 1] } } },
    issued: { net: 60, vat: 6, docs: 1, lines: 2, repeatTons: 0, byCode: { '001': { cl: [60, 6] } },
      audit: { goods: { 'Đá': { lines: 2, net: 60, vat: 6, tonQty: 2.25 } } } },
  };
  const febStats = {
    net: 200, vat: 15, docs: 2, lines: 2, repeatTons: 0,
    byCode: { '001': { cl: [20, 2] }, '002': { bt: [180, 13] } },
    audit: { goods: {
      'Đá': { lines: 1, net: 100, vat: 7, tonQty: null },
      NPK: { lines: 1, net: 100, vat: 8, tonQty: 0 },
    } },
  };
  const feb = { month: 2, posted: febStats, issued: structuredClone(febStats) };
  return {
    report: { year: 2026, report_id: 'b'.repeat(64), asOf: '08:20 ngày 20/02/2026',
      labels: { '001': 'Container', '002': 'Bốc xếp' }, months: [jan, feb] },
    adjustments: [
      { month: 1, category: '001', status: 'approved', net: 20, vat: 2 },
      { month: 2, category: '002', status: 'approved', net: -8, vat: -1 },
      { month: 2, category: '001', status: 'approved', net: 0, vat: 2 },
      ...['pending', 'rejected', 'cancelled'].map((status) => ({ month: 1, category: '001', status, net: 500, vat: 50 })),
    ],
  };
}

test('only approved changes enter the adjusted columns, raw Bravo amounts stay intact', () => {
  const snapshot = fixture();
  const original = structuredClone(snapshot);
  const ctx = selectReport(snapshot, '', 'posted');
  assert.deepEqual([ctx.net, ctx.vat, ctx.docs, ctx.lines], [300, 26, 5, 6]);
  assert.deepEqual([ctx.changes.length, ctx.plus, ctx.taxPlus], [3, 12, 3]);
  const monthly = businessTable(ctx, 'months');
  assert.deepEqual(monthly.rows, [
    ['Tháng 01', 100, 11, 20, 2, 120, 133],
    ['Tháng 02', 200, 15, -8, 1, 192, 208],
  ]);
  assert.deepEqual(monthly.total, ['Tổng cộng', 300, 26, 12, 3, 312, 341]);
  for (const view of ['items', 'goods', 'units', 'months', 'invoiceTons', 'monthlyTons', 'unitTons']) {
    const table = businessTable(ctx, view);
    assert.ok(table.rows.every((r) => r.length === table.headers.length), view);
    assert.equal(table.total.length,table.headers.length);
    assert.doesNotMatch(businessCsv(table, [ctx.name]), /Excel|Chênh|Đối chiếu|Tạm tính/i);
  }
  assert.deepEqual(snapshot, original);
});

test('month filter restricts invoices and eligible adjustments, unavailable periods reset', () => {
  const feb = selectReport(fixture(), '2', 'posted');
  assert.equal(feb.name, 'Tháng 02/2026');
  assert.deepEqual([feb.docs, feb.lines, feb.net, feb.plus, feb.taxPlus], [2, 2, 200, -8, 1]);
  assert.deepEqual(businessTable(feb, 'months').total.slice(-2), [192, 208]);
  assert.equal(feb.missing, 0);
  const snapshot = fixture();
  assert.deepEqual(selectReport(snapshot, '12', 'posted'), selectReport(snapshot, '', 'posted'));
});

test('old responses give one series including later months, never read reference or ledger cells', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months;
  jan.posted.byCode['001'] = {cl:[50,5],c5:[10,1]};
  for (const key of ['ref','diag','ledger']) {
    Object.defineProperty(jan, key, {get(){throw new Error('Legacy value read');}});
  }
  snapshot.report.months = [jan];
  snapshot.report.provisional = [jan, feb];
  snapshot.report.provisionalAsOf = '10:30 ngày 20/02/2026';
  const ctx = selectReport(snapshot, '', 'posted');
  assert.equal(ctx.asOf, snapshot.report.provisionalAsOf);
  assert.equal(ctx.net, 300);
  assert.equal(ctx.name, 'Tháng 01 – 02/2026');
  assert.equal(businessTable(ctx,'units').rows[0][1], 80);
  assert.equal(businessTable(ctx,'items').rows[0][1], 80);
  assert.equal(selectReport(snapshot, '2', 'issued').net, 200);
  assert.throws(()=>businessTable(ctx, 'ledger'), /không tồn tại/);
});

test('issued and unadjusted views show original amounts with no adjustment columns', () => {
  const snapshot = fixture();
  const issued = selectReport(snapshot, '', 'issued');
  assert.deepEqual(issued.changes, []);
  assert.deepEqual([issued.plus, issued.taxPlus, issued.net, issued.vat, issued.missing], [0, 0, 260, 21, 0]);
  snapshot.adjustments = [];
  for (const view of ['months', 'items']) {
    const table = businessTable(issued, view);
    assert.deepEqual(table.total, ['Tổng cộng', 260, 21, 281]);
    assert.equal(table.headers.length, 4);
    assert.deepEqual(businessTable(selectReport(snapshot,'','posted'),view).total, ['Tổng cộng',300,26,326]);
  }
});

test('combining 001 and 002 counts each edit once and preserves the unclassified group', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  const split = businessTable(ctx, 'items');
  const combined = businessTable(ctx, 'items', true);
  assert.deepEqual(split.rows[0].slice(1), [80, 8, 20, 4, 100, 112]);
  assert.deepEqual(split.rows[1].slice(1), [215, 17, -8, -1, 207, 223]);
  assert.deepEqual(combined.rows[0].slice(1), [295, 25, 12, 3, 307, 335]);
  assert.deepEqual(combined.rows[1], ['Chưa xác định', 5, 1, 0, 0, 5, 6]);
  assert.deepEqual(split.total, combined.total);
});

test('goods and unit tables retain original amounts, including unknowns and zeroes', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  assert.equal(ctx.missing, 5);
  const goods = businessTable(ctx, 'goods');
  assert.deepEqual(goods.rows, [
    ['Đá', 4, 195, 17, 212, 2.25],
    ['NPK', 1, 100, 8, 108, 0],
    ['Chưa xác định mặt hàng', 1, 5, 1, 6, null],
  ]);
  assert.deepEqual(goods.total, ['Tổng cộng', 6, 300, 26, 326, 2.25]);
  const units = businessTable(ctx, 'units');
  assert.deepEqual(units.rows[0].slice(1), [80, 8, 88]);
  assert.deepEqual(units.rows[3].slice(1), [5, 1, 6]);
});

const split = (fields) => ({quay:0, ambiguous:0, missing:0, other:0, adjustment:0, unknownQty:0, ...fields});

test('invoice tonnes are grouped by exact commodity and keep unknown quantities apart from zero', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months.map((m) => m.posted.audit.goods);
  jan['Đá'].tonBreakdown = split({quay:2, other:0.5, adjustment:-0.25});
  jan[''].tonBreakdown = split({unknownQty:1});
  Object.assign(feb['Đá'], {tonQty:3.375, tonBreakdown:split({ambiguous:3.375})});
  feb.NPK.tonBreakdown = split({});
  feb['Đá rời'] = {tonQty:1, tonBreakdown:split({other:1})};
  feb[''] = {tonQty:2.5, tonBreakdown:split({missing:2.5})};
  const ctx = selectReport(snapshot, '', 'posted');
  const model = businessTable(ctx,'invoiceTons');
  assert.deepEqual(model.rows, [
    ['Đá', 5.625, 2, 3.375, 0, 0.5, -0.25, 0],
    ['Chưa xác định mặt hàng', 2.5, 0, 0, 2.5, 0, 0, 1],
    ['Đá rời', 1, 0, 0, 0, 1, 0, 0],
    ['NPK', 0, 0, 0, 0, 0, 0, 0],
  ]);
  assert.deepEqual(model.total,['Tổng cộng', 9.125, 2, 3.375, 2.5, 1.5, -0.25, 1]);
  assert.equal(model.total.length, model.headers.length);
  assert.equal(ctx.tons, 9.125);
  assert.equal(ctx.unknownQty, 1);
  const monthly = businessTable(ctx, 'monthlyTons');
  assert.deepEqual(monthly.total, model.total);
  assert.deepEqual(monthly.rows[0], ['Tháng 01', 2.25, 2, 0, 0, 0.5, -0.25, 1]);
  assert.match(businessCsv(model, [ctx.name]), /Không dùng tổng này làm sản lượng thông qua/);
  const single = businessTable(selectReport(snapshot,'1','posted'),'invoiceTons');
  assert.deepEqual(single.rows[1], ['Chưa xác định mặt hàng', null, null, null, null, null, null, 1]);
  assert.deepEqual(single.total, ['Tổng cộng', 2.25, 2, 0, 0, 0.5, -0.25, 1]);
});

test('legacy and mixed snapshots retain service tonnes without inventing missing breakdowns', () => {
  const snapshot = fixture();
  const legacy = businessTable(selectReport(snapshot,'','issued'), 'invoiceTons');
  assert.deepEqual(legacy.total, ['Tổng cộng',2.25]);
  assert.match(legacy.note, /thiếu phân loại/);
  snapshot.report.months[0].issued.audit.goods['Đá'].tonBreakdown = split({quay:2.25});
  const mixed = businessTable(selectReport(snapshot,'','issued'), 'invoiceTons');
  assert.deepEqual(mixed.total, ['Tổng cộng',2.25,null,null,null,null,null,null]);
  const first = businessTable(selectReport(snapshot,'1','issued'),'invoiceTons');
  assert.deepEqual(first.total, ['Tổng cộng',2.25,2.25,0,0,0,0,0]);
});

test('tonnes by business unit keep unknowns blank and do not infer missing splits', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months.map((m)=>m.posted.audit.goods);
  jan['Đá'].tonByUnit = {cl:1.5,bt:0.75};
  feb.NPK.tonByUnit = {cl:0};
  let ctx = selectReport(snapshot, '', 'posted');
  assert.equal(ctx.hasUnits, true);
  let table = businessTable(ctx,'unitTons');
  assert.deepEqual(table.rows, [
    ['Đá',1.5,0.75,null,null,2.25],
    ['NPK',0,null,null,null,0],
  ]);
  assert.deepEqual(table.total, ['Tổng cộng',1.5,0.75,null,null,2.25]);
  feb['Đá'].tonQty = 3;
  ctx = selectReport(snapshot,'','posted');
  table = businessTable(ctx,'unitTons');
  assert.deepEqual(table.rows[0], ['Đá',null,null,null,null,5.25]);
  assert.deepEqual(table.total, ['Tổng cộng',null,null,null,null,5.25]);
});

test('empty service quantities remain unknown in totals and on the chart', () => {
  const snapshot = fixture();
  const feb = snapshot.report.months[1].posted;
  assert.equal(monthTons(feb), 0);
  feb.audit.goods.NPK.tonQty = null;
  const ctx = selectReport(snapshot,'2','posted');
  assert.equal(monthTons(feb), null);
  assert.equal(ctx.tons, null);
  assert.equal(ctx.hasUnits, false);
  assert.equal(ctx.unknownQty, null);
  assert.deepEqual(businessTable(ctx,'monthlyTons').rows,[['Tháng 02', null]]);
});

test('workbook export is pinned to the selected mode, month and report', () => {
  const snapshot = fixture();
  const key=snapshot.report.report_id;
  assert.equal(workbookPath(selectReport(snapshot, '', 'posted')), '/business/export?mode=posted&month=0&report_id='+key);
  assert.equal(workbookPath(selectReport(snapshot, '2', 'issued')), '/business/export?mode=issued&month=2&report_id='+key);
});

test('Vietnamese display distinguishes zero from unknown and shows signed differences', () => {
  assert.deepEqual([formatValue(null), formatValue(0), formatValue(1234.5678)], ['—', '0', '1.234,568']);
  assert.deepEqual([signed(20), signed(0), signed(-3)], ['+20', '0', '-3']);
  assert.equal(monthLabel(1), 'Tháng 01');
});

test('Excel CSV escapes formulas and quoted text, keeps negatives numeric, and includes totals and notes', () => {
  const csv = businessCsv({
    headers: ['Tên', 'Tấn', 'Tiền'],
    rows: [['Đá; "rời"', 1.25, -400], ['  =1+1', null, 0], ['+1', '-2', '@SUM(A1)']],
    total: ['Tổng', 1.25, -400], note: 'Dữ liệu Bravo',
  }, ['Báo cáo']);
  assert.equal(csv, [
    '\uFEFF"Báo cáo"', '"Tên";"Tấn";"Tiền"', '"Đá; ""rời""";1,25;-400',
    '"\'  =1+1";;0', '"\'+1";"\'-2";"\'@SUM(A1)"', '"Tổng";1,25;-400', '"Dữ liệu Bravo"',
  ].join('\r\n'));
});
