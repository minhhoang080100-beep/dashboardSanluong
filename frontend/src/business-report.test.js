import assert from 'node:assert/strict';
import test from 'node:test';
import { businessCsv, businessSelection, businessTable, invoiceCounts, formatValue, monthLabel, monthTons, selectReport, signed, workbookPath } from './business-report.js';

test('quarter scopes all rows and pins the archive and spec revision on export', () => {
  const snapshot = fixture();
  const {report} = snapshot;
  report.months = Array.from({length:7}, (_,i)=>({...report.months[0], month:i+1}));
  report.asOf='08:00 ngày 20/07/'+report.year;
  delete report.provisional;
  snapshot.historical = true;
  snapshot.spec_revision='b'.repeat(64);
  const choice = businessSelection(snapshot, {year:report.year, month:'Q2'});
  assert.equal(choice.month,'Q2');
  const selected = selectReport(snapshot,choice.month,'posted');
  assert.deepEqual(selected.months.map(m=>m.month),[4,5,6]);
  assert.equal(selected.net,300);
  assert.equal(selected.missingLines,3);
  assert.equal(selected.changes.length,0);
  assert.deepEqual(selected.quarters.map(q=>q.value),['Q1','Q2','Q3']);
  assert.match(selected.quarters[2].label,/Tạm tính/);
  const query = new URL(workbookPath(selected), 'https://dashboard.test').searchParams;
  assert.equal(query.get('year'),String(report.year));
  assert.equal(query.get('quarter'),'2');
  assert.equal(query.get('month'),'0');
  assert.equal(query.get('spec_revision'),snapshot.spec_revision);
  report.months.splice(4,1);
  assert.equal(businessSelection(snapshot,{year:report.year,month:'Q2'}).unavailable,true);
});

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
  for (const view of ['items', 'goods', 'units', 'months', 'statuses', 'invoiceTons', 'monthlyTons', 'unitTons']) {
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

const cargo = (lines = 0, net = 0, vat = 0, tonQty = null) => ({lines, net, vat, tonQty});

test('cargo review describes existing invoice rows without adding money, lines or tonnes twice', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months;
  jan.posted.audit.goods = {
    'Gỗ viên nén': cargo(2,80,8,2.25),
    'Dịch vụ không gắn mặt hàng': cargo(1,15,2),
    '': cargo(1,5,1),
  };
  jan.posted.cargoReview = {
    alias: cargo(1,30,3,1.5),
    inferred: cargo(1,50,5,0.75),
    service: cargo(1,15,2),
  };
  feb.posted.cargoReview = {alias:cargo(1,100,8,0), inferred:cargo(), service:cargo()};
  const ctx = selectReport(snapshot,'','posted');
  const model = businessTable(ctx,'goods');
  assert.deepEqual(model.total, ['Tổng cộng',6,300,26,326,2.25]);
  assert.equal(model.rows.length,5);
  assert.deepEqual(model.rows.find((r) => r[0] === 'Gỗ viên nén'), ['Gỗ viên nén',2,80,8,88,2.25]);
  assert.deepEqual(model.rows.find((r) => r[0] === 'Dịch vụ không gắn mặt hàng'),
    ['Dịch vụ không gắn mặt hàng',1,15,2,17,null]);
  assert.match(model.note,/2 dòng nhận diện theo mã ngoài danh mục \(130 đồng trước VAT, 11 đồng VAT, 1,5 tấn dịch vụ\)/);
  assert.match(model.note,/1 dòng suy ra từ mô tả hoặc mã dịch vụ \(50 đồng trước VAT, 5 đồng VAT, 0,75 tấn dịch vụ\)/);
  assert.match(model.note,/1 dòng dịch vụ không gắn mặt hàng.*\(15 đồng trước VAT, 2 đồng VAT\)/);
  assert.match(model.note,/1 dòng chưa xác định mặt hàng \(5 đồng trước VAT, 1 đồng VAT\)/);
  assert.ok(businessCsv(model, [ctx.name]).includes(model.note));
  const volume = businessTable(ctx,'invoiceTons');
  assert.deepEqual(volume.rows, [['Gỗ viên nén',2.25],['NPK',0]]);
  assert.equal(volume.total[1],model.total[5]);
  assert.equal(businessTable(ctx,'monthlyTons').total[1],model.total[5]);
  assert.doesNotMatch(businessTable(ctx,'items').note,/mã ngoài danh mục/);
  const single = businessTable(selectReport(snapshot,'2','posted'),'goods');
  assert.match(single.note,/1 dòng nhận diện theo mã ngoài danh mục.*0 tấn dịch vụ/);
  assert.match(single.note,/Không còn dòng chưa xác định mặt hàng/);
  assert.doesNotMatch(single.note,/phí cầu bến|suy ra từ mô tả/);
  const issued = businessTable(selectReport(snapshot,'1','issued'),'goods');
  assert.doesNotMatch(issued.note,/mã ngoài danh mục|mô tả đủ điều kiện|phí cầu bến/);
  assert.deepEqual(issued.total,['Tổng cộng',2,60,6,66,2.25]);
});

test('partial cargo review retains unclassified rows across the whole period and scopes its notes', () => {
  const snapshot = fixture();
  snapshot.report.months[1].posted.cargoReview = {alias:cargo(), inferred:cargo(1,100,7), service:cargo()};
  const ctx = selectReport(snapshot,'','posted');
  const table = businessTable(ctx,'goods');
  assert.match(table.note,/cách phân loại cho 1\/2 tháng/);
  assert.match(table.note,/1 dòng suy ra từ mô tả hoặc mã dịch vụ \(100 đồng trước VAT, 7 đồng VAT\)/);
  assert.match(table.note,/1 dòng chưa xác định mặt hàng/);
  assert.deepEqual(table.total,['Tổng cộng',6,300,26,326,2.25]);
  const legacy = businessTable(selectReport(snapshot,'1','posted'),'goods');
  assert.match(legacy.note,/1 dòng chưa gắn mặt hàng, tổng trước VAT 5 đồng/);
  assert.doesNotMatch(legacy.note,/suy ra từ mô tả/);
});

test('unrecorded money remains blank, measured zero and approved-only values stay explicit', () => {
  const snapshot = fixture();
  snapshot.report.labels['008'] = 'Văn phòng';
  snapshot.report.months[0].posted.byCode['?'].vp = [0, 0];
  const posted = selectReport(snapshot, '1', 'posted');
  assert.deepEqual(businessTable(posted, 'items').rows[2].slice(1), Array(6).fill(null));
  assert.deepEqual(businessTable(posted, 'units').rows[2].slice(1), [0, 0, 0]);
  const issued = selectReport(snapshot, '1', 'issued');
  assert.deepEqual(businessTable(issued, 'items').rows[1].slice(1), [null, null, null]);
  assert.deepEqual(businessTable(issued, 'units').rows[2].slice(1), [null, null, null]);
  snapshot.adjustments.push({ month:1, category:'008', status:'approved', net:20, vat:-1 });
  const corrected = businessTable(selectReport(snapshot, '1', 'posted'), 'items');
  assert.deepEqual(corrected.rows[2].slice(1), [null, null, 20, -1, 20, 19]);
  assert.equal(corrected.total.at(-1), 152);
});

const invoice = (docs, lines, net, vat, missingNumbers=0, matchingReferences=0) =>
  ({docs, lines, net, vat, missingNumbers, matchingReferences});

test('status totals use raw invoice fields and preserve issued documents with missing numbers', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months;
  jan.posted.invoiceStatuses = {0:invoice(2,2,40,5,1),1:invoice(1,2,60,6,1)};
  jan.issued.invoiceStatuses = {1:invoice(1,2,60,6,1)};
  feb.posted.invoiceStatuses = {1:invoice(1,1,90,7),2:invoice(1,1,110,8)};
  const model = businessTable(selectReport(snapshot,'','posted'),'statuses');
  assert.deepEqual(model.rows, [
    ['0 · Chưa phát hành', 2, 1, 2, 40, 5, 45],
    ['1 · Đã phát hành, chưa thanh toán', 2, 1, 3, 150, 13, 163],
    ['2 · Đã phát hành, đã thanh toán', 1, 0, 1, 110, 8, 118],
  ]);
  assert.deepEqual(model.total, ['Tổng cộng',5,2,6,300,26,326]);
  const issued = businessTable(selectReport(snapshot,'1','issued'),'statuses');
  assert.deepEqual(issued.total, ['Tổng cộng',1,1,2,60,6,66]);
  assert.match(issued.rows[0][0],/Đã phát hành/);
  const csv = businessCsv(issued, ['Trạng thái']);
  assert.match(csv,/Trống số HĐĐT/);
  assert.match(csv,/Cần kiểm tra thêm 1 chứng từ/);
  jan.issued.invoiceStatuses[1].matchingReferences = 1;
  const updated = businessTable(selectReport(snapshot,'1','posted'),'statuses');
  assert.match(updated.note,/Trong 1 chứng từ đã phát hành trống số HĐĐT, 1 có số chứng từ trùng số đính kèm/);
  assert.doesNotMatch(updated.note,/Cần kiểm tra thêm/);
});

test('unknown and unrecorded statuses retain their original amounts and blank missing-number count', () => {
  const snapshot = fixture();
  snapshot.report.months[0].posted.invoiceStatuses = {'?':invoice(1,1,30,6),12:invoice(2,3,70,5)};
  const model = businessTable(selectReport(snapshot,'','posted'),'statuses');
  assert.equal(model.rows[0][0], '12 · Chưa xác định');
  assert.equal(model.rows[1][0], '? · Chưa xác định');
  assert.deepEqual(model.rows[2], ['Chưa có dữ liệu trạng thái',2,null,2,200,15,215]);
  assert.deepEqual(model.total, ['Tổng cộng',5,null,6,300,26,326]);
  assert.match(model.note,/chưa lưu chi tiết/);
});

test('notes follow the period and mode, use signed VAT deltas and do not invent a missing delta', () => {
  const snapshot = fixture();
  const [jan, feb] = snapshot.report.months;
  Object.assign(jan.posted, {taxMismatch:1, vatDelta:-2, vatOnlyCount:1, vatOnly:-4});
  Object.assign(feb.posted, {taxMismatch:0, vatOnlyCount:0, vatOnly:0});
  const model = businessTable(selectReport(snapshot,'','posted'),'goods');
  assert.match(model.warning,/1 chứng từ/);
  assert.match(model.warning,/-2 đồng/);
  assert.match(model.note,/1 dòng chưa gắn mặt hàng, tổng trước VAT 5 đồng/);
  assert.match(model.note,/5 đồng thu nhập khác \(TK 711\)/);
  assert.match(model.note,/tổng VAT -4 đồng/);
  assert.match(businessCsv(model, []),/-2 đồng/);
  for (const ctx of [selectReport(snapshot,'2','posted'),selectReport(snapshot,'1','issued')]) {
    const scoped = businessTable(ctx, 'goods');
    assert.equal(scoped.warning, '');
    assert.doesNotMatch(scoped.note,/TK 711|chưa gắn|tổng VAT/);
  }
  jan.posted.vatDelta = 2;
  assert.match(selectReport(snapshot,'1','posted').revenueNotes.warning,/\+2 đồng/);
  delete jan.posted.vatDelta;
  assert.match(selectReport(snapshot,'1','posted').revenueNotes.warning,/1 chứng từ/);
  assert.doesNotMatch(selectReport(snapshot,'1','posted').revenueNotes.warning,/đồng/);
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
  assert.match(model.note, /“Thiếu mặt hàng” đã loại các dòng thuộc cột điều chỉnh/);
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
  snapshot.spec_revision = 'c'.repeat(64);
  const ctx = selectReport(snapshot, '2', 'issued');
  assert.equal(ctx.specRevision, snapshot.spec_revision);
  assert.equal(workbookPath(ctx), '/business/export?mode=issued&month=2&report_id='+key+'&spec_revision='+snapshot.spec_revision);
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

test('business view restores a valid month and permitted tab, including deep links', () => {
  const snapshot = fixture();
  assert.deepEqual(businessSelection(snapshot,null), {month:'',tab:'overview',view:'',mode:'posted',unavailable:false});
  const requested={month:2,year:2026,tab:'goods',view:'missing',mode:'issued'};
  assert.deepEqual(businessSelection(snapshot,requested), {
    month:'2',tab:'goods',view:'missing',mode:'issued',unavailable:false,
  });
  for (const change of [{year:2025}, {month:4}]) {
    const invalid=businessSelection(snapshot,{...requested,...change});
    assert.equal(invalid.month,'');
    assert.equal(invalid.unavailable,true);
  }
  const blocked=businessSelection(snapshot,{...requested,tab:'adjustments',mode:'invalid'});
  assert.equal(blocked.tab,'overview');
  assert.equal(blocked.mode,'posted');
  snapshot.can_manage=true;
  assert.equal(businessSelection(snapshot,{...requested,tab:'adjustments'}).tab,'adjustments');
  assert.equal(businessSelection(snapshot,{...requested,month:null}).unavailable,false);
});

test('unassigned cargo by month retains signed values, zero weights and unknown weights', () => {
  const snapshot=fixture();
  snapshot.report.months[1].posted.audit.goods['']={lines:1,net:-3,vat:-1,tonQty:0};
  const all=businessTable(selectReport(snapshot,'','posted'),'missing');
  assert.deepEqual(all.rows,[['Tháng 01',1,5,1,6,null],['Tháng 02',1,-3,-1,-4,0]]);
  assert.deepEqual(all.total,['Tổng cộng',2,2,0,2,0]);
  const one=businessTable(selectReport(snapshot,'1','posted'),'missing');
  assert.deepEqual(one.total,['Tổng cộng',1,5,1,6,null]);
  const issued=businessTable(selectReport(snapshot,'','issued'),'missing');
  assert.deepEqual(issued.rows,[]);
  assert.equal(issued.total,null);
  assert.match(businessCsv(all,[]),/"Tháng 02";1;-3;-1;-4;0/);
});

test('cargo classification review never double-counts any of the included types', () => {
  const snapshot=fixture();
  const old=businessTable(selectReport(snapshot,'','posted'),'methods');
  assert.deepEqual(old.rows,[['Chưa xác định mặt hàng',1,5,1,6,null]]);
  snapshot.report.months[1].posted.cargoReview={alias:cargo(), inferred:cargo(1,100,8,0), service:cargo()};
  const mixed=businessTable(selectReport(snapshot,'','posted'),'methods');
  assert.deepEqual(mixed.rows[1].slice(1),[1,100,8,108,0]);
  assert.deepEqual(mixed.rows.at(-1),old.rows[0]);
  assert.match(mixed.note,/cách phân loại cho 1\/2 tháng/);
  assert.equal(mixed.total,null);
});

test('invoice overview counts blanks only among issued documents and keeps missing diagnostics unknown', () => {
  const snapshot=fixture();
  assert.deepEqual(invoiceCounts(selectReport(snapshot,'','posted')),{issued:3,missing:null});
  snapshot.report.months[0].issued.invoiceStatuses={1:invoice(1,2,60,6,1)};
  snapshot.report.months[1].issued.invoiceStatuses={2:invoice(2,2,200,15)};
  for (const mode of ['posted','issued']) {
    assert.deepEqual(invoiceCounts(selectReport(snapshot,'',mode)),{issued:3,missing:1});
    assert.deepEqual(invoiceCounts(selectReport(snapshot,'2',mode)),{issued:2,missing:0});
  }
});

function goodsFixture() {
  const data = fixture();
  data.goods_catalog = {
    groups: ['Hàng rời','Hàng bao','Hàng container','Hàng sắt thép','Hàng khác'],
    types: {'Hàng rời':['Đá trắng','Quặng sắt'],'Hàng bao':['Phân bón']},
    entries: [
      {source:'Đá',group:'Chờ xác nhận',type:'Đá'},
      {source:'NPK',group:'Chờ xác nhận',type:'Phân bón chưa rõ quy cách'},
      {source:'',group:'Chưa xác định mặt hàng',type:'Chưa xác định mặt hàng'},
    ],
  };
  return data;
}

test('business groups reconcile once, keep template blanks, and drill down without redistributing changes', () => {
  const data = goodsFixture();
  const ctx = selectReport(data,'','posted');
  assert.equal(ctx.goodsPaths.review, 295);
  assert.equal(ctx.goodsPaths.assigned, 0);
  for (const view of ['groups','types','sources']) {
    const model = businessTable(ctx,view);
    assert.deepEqual(model.total.slice(-5),[6,300,26,326,2.25]);
    assert.equal(model.rows.reduce((sum,row)=>sum+(row.at(-4)??0),0),300);
  }
  const rows = businessTable(ctx,'groups').rows;
  assert.deepEqual(rows.slice(0,5).map((r)=>r[0]),data.goods_catalog.groups);
  assert.deepEqual(rows[1],['Hàng bao',null,null,null,null,null]);
  assert.deepEqual(rows[5],['Chờ xác nhận',5,295,25,320,2.25]);
  const blank = businessTable(ctx,'types',false,{group:'Hàng bao'});
  assert.deepEqual(blank.rows,[['Phân bón','Hàng bao',null,null,null,null,null]]);
  assert.deepEqual(blank.total.slice(-5), [null,null,null,null,null]);
  const detail = businessTable(ctx,'sources',false,{group:'Chờ xác nhận',kind:'Phân bón chưa rõ quy cách'});
  assert.deepEqual(detail.rows,[['NPK','Chờ xác nhận','Phân bón chưa rõ quy cách',1,100,8,108,0]]);
  assert.deepEqual(detail.total.slice(-5),[1,100,8,108,0]);
  assert.match(businessCsv(detail,[]),/"NPK";"Chờ xác nhận";"Phân bón chưa rõ quy cách"/);
  const issued = selectReport(data,'1','issued');
  assert.deepEqual(businessTable(issued,'groups').total.slice(-5),[2,60,6,66,2.25]);
  assert.equal(issued.goodsPaths.review,60);
});

test('supplemented paths replace only their source, period and invoice mode, retaining pending amounts', () => {
  const data = goodsFixture();
  const [jan, feb] = data.report.months;
  const stone = {group:'Hàng rời',type:'Đá trắng'};
  const bag = {group:'Hàng bao',type:'Phân bón'};
  jan.posted.goods_splits = {'Đá':[
    {...stone,lines:2,net:60,vat:6,tonQty:2.25},
    {group:'Chờ xác nhận',type:'Đá',lines:1,net:35,vat:4,tonQty:null},
  ]};
  jan.issued.goods_splits = {'Đá':[{...stone,...jan.issued.audit.goods['Đá']}]};
  feb.posted.goods_splits = {NPK:[{...bag,...feb.posted.audit.goods.NPK}]};
  const original = structuredClone(data);
  const ctx = selectReport(data,'','posted');
  const {supplementedLines,reviewLines,review,assigned,assignedLines} = ctx.goodsPaths;
  assert.deepEqual([supplementedLines,reviewLines,review,assigned,assignedLines],[3,2,135,160,3]);
  for (const view of ['groups','types','sources']) {
    const table = businessTable(ctx,view);
    assert.deepEqual(table.total.slice(-5),[6,300,26,326,2.25]);
    for (const [i,value] of table.total.slice(-5).entries()) {
      assert.equal(table.rows.reduce((sum,row)=>sum+(row.at(i-5)??0),0),value);
    }
    assert.match(table.note,/3 dòng đã được bổ sung quy cách/);
  }
  const groups = businessTable(ctx,'groups');
  assert.deepEqual(groups.rows[0],['Hàng rời',2,60,6,66,2.25]);
  assert.deepEqual(groups.rows[1],['Hàng bao',1,100,8,108,0]);
  assert.deepEqual(groups.rows[5],['Chờ xác nhận',2,135,11,146,null]);
  const resolved = businessTable(ctx,'types',false,{group:'Hàng bao'});
  assert.deepEqual(resolved.rows,[['Phân bón','Hàng bao',1,100,8,108,0]]);
  assert.deepEqual(resolved.total.slice(-5),[1,100,8,108,0]);
  const pending = businessTable(ctx,'sources',false,{group:'Chờ xác nhận',kind:'Đá'});
  assert.deepEqual(pending.rows,[['Đá','Chờ xác nhận','Đá',2,135,11,146,null]]);
  assert.deepEqual(pending.total.slice(-5),[2,135,11,146,null]);
  const csv = businessCsv(businessTable(ctx,'sources'),[]);
  assert.match(csv,/"Đá";"Hàng rời";"Đá trắng";2;60;6;66;2,25/);
  assert.match(csv,/"Đá";"Chờ xác nhận";"Đá";2;135;11;146;\r\n/);
  assert.match(csv,/3 dòng đã được bổ sung quy cách/);
  const issued = selectReport(data,'1','issued');
  assert.equal(issued.goodsPaths.reviewLines,0);
  assert.equal(issued.goodsPaths.supplementedLines,2);
  const untouched = selectReport(data,'2','issued');
  assert.equal(untouched.goodsPaths.reviewLines,2);
  assert.equal(untouched.goodsPaths.supplementedLines,0);
  assert.doesNotMatch(businessTable(untouched,'groups').note,/bổ sung quy cách/);
  assert.deepEqual(businessTable(ctx,'invoiceTons').rows,[['Đá',2.25],['NPK',0]]);
  assert.deepEqual(data,original);
});

test('an incomplete split falls back to the original Bravo totals', () => {
  const data = goodsFixture();
  data.report.months[0].posted.goods_splits = {'Đá':[
    {group:'Hàng rời',type:'Đá trắng',lines:2,net:60,vat:6,tonQty:2.25},
  ]};
  const ctx = selectReport(data,'','posted');
  assert.equal(ctx.goodsPaths,null);
  assert.deepEqual(businessTable(ctx,'groups'),businessTable(ctx,'goods'));
  const feb = data.report.months[1].posted;
  feb.goods_splits = {NPK:[{group:'Hàng bao',type:'Phân bón',...feb.audit.goods.NPK,tonQty:null}]};
  assert.equal(selectReport(data,'2','posted').goodsPaths,null);
});

function blankSourceFixture() {
  const data = goodsFixture();
  const [jan,feb] = data.report.months;
  const missing = 'Chưa xác định mặt hàng';
  const stone = {group:'Hàng rời',type:'Đá trắng'};
  const classified = {...stone,lines:2,net:60,vat:6,tonQty:2.25};
  jan.posted.audit.goods = {'':{lines:4,net:100,vat:11,tonQty:2.25,tonByUnit:{cl:2.25}}};
  jan.posted.goods_splits = {'':[classified,{group:missing,type:missing,lines:2,net:40,vat:5,tonQty:null}]};
  jan.issued.audit.goods = {'':{lines:2,net:60,vat:6,tonQty:2.25}};
  jan.issued.goods_splits = {'':[classified]};
  const goods = feb.posted.audit.goods;
  goods[''] = goods.NPK;
  delete goods.NPK;
  feb.posted.goods_splits = {'Đá':[{...stone,...goods['Đá']}]};
  return data;
}

test('confirmed blank names and pending specifications reconcile by source, month and invoice scope', () => {
  const data = blankSourceFixture();
  const original = structuredClone(data);
  const ctx = selectReport(data,'','posted');
  const paths = ctx.goodsPaths;
  assert.deepEqual([paths.supplementedLines,paths.missingSupplementedLines,paths.namedSupplementedLines],[3,2,1]);
  assert.deepEqual([paths.assigned,paths.assignedLines,paths.reviewLines,ctx.missingLines,ctx.missing],[160,3,0,3,140]);
  assert.deepEqual(ctx.missingByMonth.map(g=>g.lines),[2,1]);
  for (const view of ['groups','types','sources']) {
    const model = businessTable(ctx,view);
    assert.deepEqual(model.total.slice(-5),[6,300,26,326,2.25]);
    assert.deepEqual(model.total.slice(-5).map((_,i)=>model.rows.reduce((sum,r)=>sum+(r.at(i-5)??0),0)),model.total.slice(-5));
    assert.match(model.note,/2 dòng được nhân viên phân loại/);
    assert.match(model.note,/1 dòng đã được bổ sung quy cách/);
  }
  const types = businessTable(ctx,'types',false,{group:'Hàng rời'});
  assert.deepEqual(types.rows[0],['Đá trắng','Hàng rời',3,160,13,173,2.25]);
  const sources = businessTable(ctx,'sources',false,{group:'Hàng rời',kind:'Đá trắng'});
  assert.match(businessCsv(sources,[]),/"Trống tên trên Bravo";"Hàng rời";"Đá trắng";2;60;6;66;2,25/);
  assert.deepEqual(businessTable(ctx,'missing').rows,[
    ['Tháng 01',2,40,5,45,null],['Tháng 02',1,100,8,108,0],
  ]);
  assert.deepEqual(businessTable(ctx,'missing').total,['Tổng cộng',3,140,13,153,0]);
  const jan = selectReport(data,'1','posted');
  assert.equal(jan.missingByMonth[0].tonByUnit,undefined);
  assert.equal(jan.audit[0].goods[''].tonByUnit.cl,2.25);
  assert.deepEqual(businessTable(jan,'methods').rows.map(r=>r.slice(1)),[[2,60,6,66,2.25],[2,40,5,45,null]]);
  assert.match(businessCsv(businessTable(jan,'missing'),[]),/"Tháng 01";2;40;5;45;\r\n/);
  const issued = selectReport(data,'1','issued');
  assert.deepEqual([issued.missing,issued.missingLines,issued.missingByMonth],[0,0,[null]]);
  assert.equal(businessTable(issued,'missing').total,null);
  assert.deepEqual(businessTable(issued,'methods').rows.map(r=>r.slice(1)),[[2,60,6,66,2.25]]);
  assert.match(businessTable(issued,'groups').note,/Không còn dòng chưa xác định mặt hàng/);
  assert.match(businessTable(issued,'invoiceTons').note,/phân loại gốc/);
  assert.equal(businessTable(issued,'invoiceTons').total[1],2.25);
  assert.deepEqual(data,original);
});

test('confirmed blank names are isolated by quarter and invalid partitions fall back to Bravo', () => {
  const data = blankSourceFixture();
  const [jan,feb] = data.report.months;
  data.report.months.push({...feb,month:3}, {...jan,month:4});
  data.report.asOf = '08:00 ngày 20/04/2026';
  const first = selectReport(data,'Q1','posted');
  const second = selectReport(data,'Q2','posted');
  assert.deepEqual([first.missingLines,first.missing,first.goodsPaths.supplementedLines],[4,240,4]);
  assert.deepEqual([second.missingLines,second.missing,second.goodsPaths.supplementedLines],[2,40,2]);
  assert.deepEqual(businessTable(second,'missing').rows,[['Tháng 04',2,40,5,45,null]]);
  assert.equal(selectReport(data,'Q2','issued').missingLines,0);
  const parts = jan.posted.goods_splits[''];
  for (const change of [{net:45},{vat:6},{lines:1},{type:'Không hợp lệ'},{tonQty:12}]) {
    jan.posted.goods_splits[''] = [parts[0],{...parts[1],...change}];
    const fallback = selectReport(data,'1','posted');
    assert.equal(fallback.goodsPaths,null);
    assert.deepEqual([fallback.missing,fallback.missingLines],[100,4]);
    assert.deepEqual(businessTable(fallback,'missing').rows,[['Tháng 01',4,100,11,111,2.25]]);
  }
});

test('two Bravo spellings of one type sum signed values and stale catalogues fall back to original names', () => {
  const data = fixture();
  const goods = data.report.months[0].posted.audit.goods;
  delete goods['Đá'];
  goods['Ngô Rời'] = {net:105,vat:11,tonQty:2.25,lines:2};
  goods['Ngô hạt'] = {net:-10,vat:-1,tonQty:null,lines:1};
  const feed = {group:'Hàng rời',type:'Thức ăn gia súc'};
  data.goods_catalog = {groups:['Hàng rời'],entries:[
    {source:'Ngô hạt',...feed}, {source:'Ngô Rời',...feed},
    {source:'',group:'Chưa xác định mặt hàng',type:'Chưa xác định mặt hàng'},
  ]};
  const ctx = selectReport(data,'1','posted');
  const model = businessTable(ctx,'types',false,{group:'Hàng rời'});
  assert.deepEqual(model.rows,[['Thức ăn gia súc','Hàng rời',3,95,10,105,2.25]]);
  assert.equal(ctx.goodsPaths.assigned,95);
  assert.equal(businessTable(ctx,'sources',false,{group:feed.group,kind:feed.type}).rows.length,2);
  const incomplete = selectReport(data,'','posted');
  assert.equal(incomplete.goodsPaths,null);
  assert.deepEqual(businessTable(incomplete,'groups'),businessTable(incomplete,'goods'));
});
