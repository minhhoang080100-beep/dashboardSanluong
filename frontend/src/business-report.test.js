import assert from 'node:assert/strict';
import test from 'node:test';
import { businessCsv, businessTable, formatValue, monthLabel, selectReport, signed } from './business-report.js';

function fixture() {
  const audit = {
    matched: 1, vatOnly: 2, vatOnlyCount: 1, weights: 1, weight: 3, weightCompared: 1, weightEqual: 1,
    evidence: [{ metric: 'vat', amount: 2, label: 'Chỉ thuế' }, { metric: 'net', amount: -5, label: 'Cần kiểm tra' }],
    shifts: [{ unit: 'bt', source: '001', target: '002', net: 35, sheet: 'T01', row: 5 }],
    goods: {
      'Đá': { lines: 3, net: 95, vat: 10, tonQty: 2.25 },
      '': { lines: 1, net: 5, vat: 1, tonQty: null },
    },
  };
  const jan = {
    month: 1, c5Count: 2,
    ref: { net: 90, vat: 8, items: { '001': 10, '002': 80 }, matrix: { '001': { cl: null } },
      units: { cl: 30, c5: 10, bt: 50, vp: 0 }, throughput: 8, handling: 12 },
    posted: { net: 100, vat: 11, docs: 3, lines: 4, unknown: 1, candidates: 1, candidateNet: 10,
      repeatTons: 1, tonQty: 2.25, audit,
      byCode: { '001': { cl: [50, 5], c5: [10, 1] }, '002': { bt: [35, 4] }, '?': { other: [5, 1] } } },
    issued: { net: 60, vat: 6, docs: 1, lines: 2, unknown: 0, candidates: 1, candidateNet: 10,
      repeatTons: 0, tonQty: 2.25, byCode: { '001': { cl: [50, 5], c5: [10, 1] } },
      audit: { ...audit, vatOnly: 0, vatOnlyCount: 0, shifts: [], evidence: [],
        goods: { 'Đá': { lines: 2, net: 60, vat: 6, tonQty: 2.25 } } } },
    diag: { reportCL: 5, reportBT: 3, teu: 1, warnings: ['Thiếu mã'], cargo: [
      { name: 'Đá', flow: 'Nhập', cl: 5, bt: null, total: 5 },
      { name: 'Đá', flow: 'Xuất', cl: null, bt: 3, total: 3 },
    ] },
    ledger: { issues: [['bt', 'T01', 5, 'Chưa phân bổ']], units: { bt: { net: null }, cl: { net: 40 } } },
  };
  const febStats = {
    net: 200, vat: 15, docs: 2, lines: 2, unknown: 0, candidates: 0, candidateNet: 0, repeatTons: 0, tonQty: 0,
    byCode: { '001': { cl: [20, 2] }, '002': { bt: [180, 13] } },
    audit: { matched: 2, vatOnly: 0, vatOnlyCount: 0, weights: 0, weight: null, weightCompared: 0,
      weightEqual: 0, shifts: [], goods: {
        'Đá': { lines: 1, net: 100, vat: 7, tonQty: null },
        NPK: { lines: 1, net: 100, vat: 8, tonQty: 0 },
      } },
  };
  const feb = {
    month: 2, c5Count: 0, posted: febStats, issued: structuredClone(febStats),
    ref: { net: 220, vat: 17, items: { '001': 20, '002': 200 }, matrix: { '001': { cl: 20 } },
      units: { cl: 20, c5: 0, bt: 200, vp: 0 }, throughput: 9, handling: 15 },
    diag: { reportCL: 9, reportBT: 0, teu: null, warnings: [],
      cargo: [{ name: 'Đá', flow: 'Nhập', cl: 9, bt: null, total: 9 }] },
    ledger: { issues: [], units: { bt: { net: 200 }, cl: { net: 20 } } },
  };
  return {
    report: { year: 2026, labels: { '001': 'Container', '002': 'Bốc xếp' }, months: [jan, feb] },
    adjustments: [
      { month: 1, category: '001', status: 'approved', net: 20, vat: 2 },
      { month: 2, category: '002', status: 'approved', net: -8, vat: -1 },
      { month: 2, category: '001', status: 'approved', net: 0, vat: 2 },
      ...['pending', 'rejected', 'cancelled'].map((status) => ({ month: 1, category: '001', status, net: 500, vat: 50 })),
    ],
  };
}

test('only approved posted amounts enter the adjusted columns, raw Bravo and Excel stay intact', () => {
  const snapshot = fixture();
  const original = structuredClone(snapshot);
  const ctx = selectReport(snapshot, '', 'posted');
  assert.deepEqual([ctx.net, ctx.vat, ctx.excel, ctx.excelTax, ctx.delta], [300, 26, 310, 25, -10]);
  assert.deepEqual([ctx.changes.length, ctx.plus, ctx.taxPlus], [3, 12, 3]);
  const monthly = businessTable(ctx, 'months');
  assert.deepEqual(monthly.rows, [
    ['Tháng 01', 100, 90, 10, 11, 20, 2, 120, 133],
    ['Tháng 02', 200, 220, -20, 15, -8, 1, 192, 208],
  ]);
  assert.deepEqual(monthly.total, ['Tổng cộng', 300, 310, -10, 26, 12, 3, 312, 341]);
  for (const view of ['items', 'goods', 'units', 'cargo', 'throughput', 'weight', 'vat', 'c5', 'shifts',
    'issues', 'ledger', 'evidence']) {
    const table = businessTable(ctx, view);
    assert.ok(table.rows.every((r) => r.length === table.headers.length), view);
    businessCsv(table, [ctx.name]);
  }
  assert.deepEqual(snapshot, original);
});

test('selecting a month restricts both the reference totals and the eligible adjustments', () => {
  const feb = selectReport(fixture(), '2', 'posted');
  assert.equal(feb.name, 'Tháng 02/2026');
  assert.deepEqual([feb.docs, feb.lines, feb.net, feb.excel, feb.plus, feb.taxPlus], [2, 2, 200, 220, -8, 1]);
  assert.deepEqual(businessTable(feb, 'months').total.slice(-2), [192, 208]);
  assert.deepEqual(businessTable(feb, 'issues').rows, []);
  assert.equal(feb.missing, 0);
  assert.equal(feb.teu, null);
});

test('a month absent from a newer snapshot resets the period and computes all available months', () => {
  const snapshot = fixture();
  assert.deepEqual(selectReport(snapshot, '12', 'posted'), selectReport(snapshot, '', 'posted'));
});

test('reports exported without Excel diagnostics keep unavailable data blank and revenue usable', () => {
  const snapshot = fixture();
  for (const month of snapshot.report.months) {
    month.diag = {};
    delete month.ledger;
  }
  const ctx = selectReport(snapshot, '', 'posted');
  assert.equal(ctx.net, 300);
  assert.equal(ctx.teu, null);
  const ledger = businessTable(ctx, 'ledger');
  assert.equal(ledger.total[2], null);
  assert.equal(ledger.total[5], null);
  assert.deepEqual(businessTable(ctx, 'weight').total.slice(4, 6), [null, null]);
  assert.deepEqual(businessTable(ctx, 'issues').rows, []);
  assert.equal(businessTable(ctx, 'cargo').total, null);
  assert.deepEqual(businessTable(ctx, 'throughput').total.slice(1), [null, null, 17, 27, null]);
});

test('issued view excludes approved changes including VAT-only changes and hides edit columns', () => {
  const ctx = selectReport(fixture(), '', 'issued');
  assert.deepEqual(ctx.changes, []);
  assert.deepEqual([ctx.plus, ctx.taxPlus, ctx.net, ctx.vat, ctx.missing], [0, 0, 260, 21, 0]);
  for (const view of ['months', 'items']) {
    const table = businessTable(ctx, view);
    assert.deepEqual(table.total, ['Tổng cộng', 260, 310, -50, 21, 281]);
    assert.equal(table.headers.length, 6);
  }
  assert.deepEqual(businessTable(ctx, 'evidence').rows, []);
});

test('combining 001 and 002 counts each edit once and preserves the unclassified group', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  const split = businessTable(ctx, 'items');
  const combined = businessTable(ctx, 'items', true);
  assert.deepEqual(split.rows[0].slice(1), [80, 30, 50, 8, 20, 4, 100, 112]);
  assert.deepEqual(split.rows[1].slice(1), [215, 280, -65, 17, -8, -1, 207, 223]);
  assert.deepEqual(combined.rows[0].slice(1), [295, 310, -15, 25, 12, 3, 307, 335]);
  assert.deepEqual(combined.rows[1], ['Chưa xác định', 5, null, null, 1, 0, 0, 5, 6]);
  assert.deepEqual(split.total, combined.total);
  assert.match(split.note, /để trống mã 001/);
});

test('goods, unit and provisional C5 tables retain original amounts, including unknowns and zeroes', () => {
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
  assert.deepEqual(units.rows[0].slice(1), [80, 60, 20, 8, 88]);
  assert.deepEqual(units.rows[3].slice(1), [5, null, null, 1, 6]);
  assert.deepEqual(businessTable(ctx, 'c5').total.slice(1), [2, 1, 1, 10, 10, 0]);
});

test('cargo retains both directions, unknown site quantities and unreported TEU', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  assert.deepEqual([ctx.tons, ctx.teu], [17, null]);
  const cargo = businessTable(ctx, 'cargo');
  assert.deepEqual(cargo.rows, [['Đá', 'Nhập', 14, null, 14], ['Đá', 'Xuất', null, 3, 3]]);
  assert.deepEqual(cargo.total.slice(2), [14, 3, 17]);
  assert.deepEqual(businessTable(ctx, 'throughput').total.slice(1), [14, 3, 17, 27, null]);
  assert.deepEqual(businessTable(ctx, 'weight').total.slice(1), [5, 1, 3, 1, 1, 2.25]);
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
  assert.equal(ctx.tons, 17);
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

test('provisional months stay separate from Excel totals, periods and adjustments in both modes', () => {
  const snapshot = fixture();
  assert.equal(selectReport(snapshot,'','posted',true),null);
  snapshot.report.provisional = snapshot.report.months.map(({month, posted, issued}) =>
    ({month:month+10, posted:structuredClone(posted), issued:structuredClone(issued)}));
  snapshot.adjustments.push({month:11, category:'001', status:'approved', net:999, vat:1});
  const current = selectReport(snapshot,'11','posted');
  assert.deepEqual([current.period, current.net, current.plus, current.tons], ['',300,12,17]);
  const later = selectReport(snapshot,'1','posted',true);
  assert.deepEqual(later.periods.map((m) => m.month), [11,12]);
  assert.deepEqual([later.period,later.plus,later.excel,later.delta,later.tons,later.teu], ['',0,null,null,null,null]);
  const monthly = businessTable(later,'months');
  assert.deepEqual(monthly.total, ['Tổng tạm tính',5,6,300,26,326,2.25]);
  assert.deepEqual(monthly.rows[0], ['Tháng 11',3,4,100,11,111,2.25]);
  assert.equal(monthly.headers.length, monthly.total.length);
  assert.equal(businessTable(later,'goods').total[2],300);
  const issued = selectReport(snapshot,'11','issued',true);
  assert.equal(issued.name,'Tháng 11/2026');
  assert.deepEqual(businessTable(issued,'months').total,['Tổng tạm tính',1,2,60,6,66,2.25]);
  assert.deepEqual(businessTable(issued,'goods').total,['Tổng cộng',2,60,6,66,2.25]);
  assert.equal(businessTable(issued,'invoiceTons').rows.length,1);
});

test('VAT simulations and evidence leave the original discrepancy unchanged', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  const vat = businessTable(ctx, 'vat');
  assert.deepEqual(vat.rows[0].slice(1), [11, 8, 3, 1, 2, 1]);
  assert.deepEqual(vat.total.slice(1), [26, 25, 1, 1, 2, -1]);
  const evidence = businessTable(ctx, 'evidence');
  assert.deepEqual(evidence.rows.map((r) => r.slice(1, 4)), [[10, -5, 15], [3, 2, 1]]);
  assert.deepEqual([ctx.delta, ctx.plus, ctx.taxPlus], [-10, 12, 3]);
});

test('unresolved ledger amounts stay blank and warnings retain their source locations', () => {
  const ctx = selectReport(fixture(), '', 'posted');
  assert.deepEqual(businessTable(ctx, 'issues').rows, [
    ['Tháng 01', 'Sản lượng', '—', null, 'Thiếu mã'],
    ['Tháng 01', 'Bến Thủy', 'T01', 5, 'Chưa phân bổ'],
  ]);
  assert.deepEqual(businessTable(ctx, 'shifts').rows[0].slice(1), ['Bến Thủy', '001', '002', 35, 'T01 · dòng 5']);
  const ledger = businessTable(ctx, 'ledger');
  assert.deepEqual(ledger.total.slice(1), [300, null, 310, -10, null, 3]);
  assert.deepEqual(ledger.rows[1].slice(1), [200, 220, 220, -20, 0, 2]);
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
    total: ['Tổng', 1.25, -400], note: 'Chỉ đối chiếu',
  }, ['Báo cáo']);
  assert.equal(csv, [
    '\uFEFF"Báo cáo"', '"Tên";"Tấn";"Tiền"', '"Đá; ""rời""";1,25;-400',
    '"\'  =1+1";;0', '"\'+1";"\'-2";"\'@SUM(A1)"', '"Tổng";1,25;-400', '"Chỉ đối chiếu"',
  ].join('\r\n'));
});
