const numbers = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 3 });
export const formatValue = (n) => n == null ? '—' : typeof n === 'number' ? numbers.format(n) : n;
export const signed = (n) => (n > 0 ? '+' : '') + formatValue(n);
export const monthLabel = (m) => 'Tháng ' + String(m).padStart(2, '0');
const sites = { cl: 'Cửa Lò', bt: 'Bến Thủy', vp: 'Văn phòng', other: 'Thu nhập khác' };
const summary = (rows, fn) => {
  let total = 0;
  for (const r of rows) {
    const value = fn(r);
    if (!Number.isFinite(value)) return null;
    total += value;
  }
  return Number(total.toFixed(3));
};
const known = (rows, fn) => {
  const present = rows.filter((r) => fn(r) != null);
  return present.length ? summary(present, fn) : null;
};
const byValue = (idx) => (a, b) => Math.abs(b[idx] || 0) - Math.abs(a[idx] || 0);
const pull = (rows, field) => summary(rows, (r) => r[field]);


export function monthTons(stats) {
  return known(Object.values(stats.audit.goods), (g) => g.tonQty);
}

export function selectReport(snapshot, period, mode) {
  const {report, adjustments} = snapshot;
  // Older servers returned the last invoices in a second array. Prefer new data on overlap.
  const byMonth = new Map(report.months.map((m) => [m.month, m]));
  for (const m of report.provisional || []) if (!byMonth.has(m.month)) byMonth.set(m.month, m);
  const periods = [...byMonth.values()].sort((a, b) => a.month - b.month);
  if (!periods.length) return null;
  const selected = periods.some((m) => String(m.month) === period) ? period : '';
  const months = periods.filter((m) => !selected || String(m.month) === selected);
  const changes = adjustments.filter((a) => a.status === 'approved' && mode === 'posted'
    && months.some((m) => m.month === a.month));
  const stats = months.map((m) => m[mode]);
  const audit = stats.map((s) => s.audit);
  const goods = audit.flatMap((a) => Object.values(a.goods));
  const days = months.map((m) => monthLabel(m.month));
  const name = days.length === 1 ? days[0] : days[0] + ' – ' + days.at(-1).slice(-2);
  return {
    report, periods, changes, mode, months, stats, audit, period: selected, name: name + '/' + report.year,
    asOf: report.provisionalAsOf || report.asOf,
    net: pull(stats, 'net'), vat: pull(stats, 'vat'), docs: pull(stats, 'docs'), lines: pull(stats, 'lines'),
    plus: pull(changes, 'net'), taxPlus: pull(changes, 'vat'),
    tons: known(goods, (g) => g.tonQty),
    repeatTons: pull(stats, 'repeatTons'),
    unknownQty: goods.length ? summary(goods, (g) => g.tonBreakdown?.unknownQty) : null,
    hasUnits: goods.some((g) => g.tonByUnit),
    missing: summary(audit, (a) => a.goods['']?.net ?? 0),
  };
}

function table(headers, rows, note, total = null, signs = []) {
  return { headers, rows, note, total, signs };
}

function amountRows(ctx, monthly, combined) {
  const { report, months, stats, mode, changes, net, vat } = ctx;
  const adjusted = changes.length > 0;
  function line(name, amount, tax, edits) {
    const change = pull(edits, 'net'), taxChange = pull(edits, 'vat');
    return [name, amount, tax, ...(adjusted ? [change, taxChange, amount + change] : []),
      amount + change + tax + taxChange];
  }
  let rows;
  if (monthly) {
    rows = months.map((m) => line(monthLabel(m.month), m[mode].net, m[mode].vat,
      changes.filter((a) => a.month === m.month)));
  } else {
    const groups = Object.keys(report.labels).sort().map((key) => [key]);
    if (combined && report.labels['001'] && report.labels['002']) {
      groups.splice(0, groups.length, ['001','002'], ...groups.filter(([code]) => !['001','002'].includes(code)));
    }
    if (stats.some((s) => s.byCode['?'])) groups.push(['?']);
    rows = groups.map((codes) => {
      const pieces = stats.flatMap((s) => codes.flatMap((c) => Object.values(s.byCode[c] || {})));
      const code = codes[0];
      const name = codes.length > 1 ? '001 + 002 · Container và bốc xếp'
        : code === '?' ? 'Chưa xác định' : code + ' · ' + report.labels[code];
      return line(name, summary(pieces, (r) => r[0]), summary(pieces, (r) => r[1]),
        changes.filter((a) => codes.includes(a.category)));
    });
  }
  const note = adjusted ? 'Hai cột cuối đã tính các khoản điều chỉnh được duyệt. Số gốc của Bravo giữ nguyên.'
    : 'Số gốc từ chứng từ Bravo, đơn vị đồng.';
  return table([monthly ? 'Tháng' : 'Khoản mục','Bravo trước VAT','VAT gốc',
    ...(adjusted ? ['Điều chỉnh trước VAT','Điều chỉnh VAT','Sau duyệt trước VAT'] : []),'Tổng sau VAT'],
  rows, note, line('Tổng cộng', net, vat, changes), adjusted ? [3,4] : []);
}

function groupGoods(audit) {
  const groups = new Map();
  for (const item of audit) for (const [key, value] of Object.entries(item.goods)) {
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(value);
  }
  return [...groups.entries()];
}

function goodsTable({audit, lines, net, vat, missing}) {
  const rows = groupGoods(audit).map(([key, grouped]) => {
    const n = pull(grouped, 'net'), v = pull(grouped, 'vat');
    return [key || 'Chưa xác định mặt hàng', pull(grouped, 'lines'), n, v, n + v, known(grouped,(g) => g.tonQty)];
  }).sort(byValue(2));
  return table(['Nhóm mặt hàng Bravo','Dòng','Trước VAT','VAT','Sau VAT','Tấn dịch vụ'], rows,
    'Số gốc theo danh mục Bravo. Còn ' + formatValue(missing) + ' đồng trước VAT chưa gắn nhóm. Tấn dịch vụ có thể lặp qua nhiều dịch vụ của một lô hàng.',
    ['Tổng cộng', lines, net, vat, net+vat, known(rows,(r) => r[5])]);
}

const tonNote = 'Tấn dịch vụ có thể lặp trên một lô hàng. Không dùng tổng này làm sản lượng thông qua.';

function invoiceTons({audit, months}, monthly) {
  const groups = groupGoods(audit);
  const all = groups.flatMap(([, entries]) => entries);
  const columns = all.some((g) => g.tonBreakdown) ? [
    ['quay', 'Bốc xếp 002 cần xác minh (tấn)'], ['ambiguous', 'Chưa tách được (tấn)'],
    ['missing', 'Thiếu mặt hàng (tấn)'], ['other', 'Dịch vụ khác (tấn)'],
    ['adjustment', 'Điều chỉnh hoặc lượng, tiền ≤ 0 (tấn)'], ['unknownQty', 'Dòng thiếu số lượng'],
  ] : [];
  function line(name, entries) {
    const tons = known(entries, (g) => g.tonQty);
    const split = columns.map(([field]) => {
      if (!entries.length || (tons == null && field !== 'unknownQty')) return null;
      return summary(entries, (g) => g.tonBreakdown?.[field]);
    });
    return [name, tons, ...split];
  }
  const rows = monthly ? months.map((m,i) => line(monthLabel(m.month), Object.values(audit[i].goods)))
    : groups.filter(([, entries]) => entries.some((g) => g.tonQty != null || g.tonBreakdown?.unknownQty))
      .map(([name, entries]) => line(name || 'Chưa xác định mặt hàng', entries)).sort(byValue(1));
  const notes = [tonNote];
  if (columns.length) {
    notes.push('Nhóm 002 cần xác minh có một dòng bốc xếp qua cầu phù hợp cho cùng chứng từ và mặt hàng. Chưa tách được khi có nhiều dòng phù hợp hoặc chưa rõ xí nghiệp.',
      'Dòng thiếu số lượng được đếm riêng, không quy đổi thành tấn.');
    if (all.some((g) => !g.tonBreakdown)) notes.push('Một số tháng thiếu phân loại. Các tổng chưa đủ căn cứ được để trống.');
  } else if (all.length) notes.push('Bản dữ liệu cũ thiếu phân loại. Cần cập nhật từ Bravo để xem chi tiết.');
  return table([monthly ? 'Tháng' : 'Mặt hàng Bravo','Tấn dịch vụ', ...columns.map(([, title]) => title)], rows,
    notes.join(' '), rows.length ? line('Tổng cộng', all) : null);
}

function unitTons({audit}) {
  const groups = groupGoods(audit);
  const columns = Object.keys(sites);
  function line(name, entries) {
    const withQuantity = entries.filter((g) => g.tonQty != null);
    const split = columns.map((unit) => withQuantity.some((g) => !g.tonByUnit)
      ? null : known(withQuantity, (g) => g.tonByUnit[unit]));
    return [name, ...split, known(withQuantity, (g) => g.tonQty)];
  }
  const rows = groups.filter(([, entries]) => entries.some((g) => g.tonQty != null || g.tonBreakdown?.unknownQty))
    .map(([name, entries]) => line(name || 'Chưa xác định mặt hàng', entries)).sort(byValue(5));
  return table(['Mặt hàng Bravo', ...columns.map((k) => sites[k]+' (tấn)'), 'Tấn dịch vụ'], rows,
    tonNote + ' Dấu gạch ngang biểu thị chưa có số lượng xác định. Cửa Lò bao gồm Bến số 5.',
    rows.length ? line('Tổng cộng', groups.flatMap(([, entries]) => entries)) : null);
}

function unitTable({stats, net, vat}) {
  const rows = Object.entries(sites).map(([key,label]) => {
    const keys = key === 'cl' ? ['cl','c5'] : [key];
    const parts = stats.flatMap((s) => Object.values(s.byCode).flatMap((units) => keys.map((k) => units[k]).filter(Boolean)));
    const n = summary(parts,(r) => r[0]), v = summary(parts,(r) => r[1]);
    return [label, n, v, n+v];
  });
  return table(['Đơn vị','Bravo trước VAT','VAT gốc','Tổng sau VAT'], rows,
    'Số gốc theo tài khoản Bravo. Cửa Lò bao gồm Bến số 5. Thu nhập khác chưa phân bổ cho từng đơn vị.',
    ['Tổng cộng', net, vat, net+vat]);
}

export function businessTable(ctx, view, combined = false) {
  if (view === 'invoiceTons' || view === 'monthlyTons') return invoiceTons(ctx, view === 'monthlyTons');
  if (view === 'unitTons') return unitTons(ctx);
  if (view === 'goods') return goodsTable(ctx);
  if (view === 'items' || view === 'months') return amountRows(ctx, view === 'months', combined);
  if (view === 'units') return unitTable(ctx);
  throw new Error('Bảng báo cáo Kinh doanh không tồn tại.');
}

export function workbookPath({mode, period, report}) {
  const query = new URLSearchParams({mode, month: period || '0', report_id: report.report_id});
  return '/business/export?' + query.toString();
}

export function businessCsv(model, meta) {
  const cell = (x) => {
    if (x == null) return '';
    if (typeof x === 'number') return String(x).replace('.',',');
    let text = String(x);
    if (/^\s*[=+\-@]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"','""') + '"';
  };
  const rows = [meta, model.headers, ...model.rows, ...(model.total ? [model.total] : []), [model.note]];
  return '\uFEFF' + rows.map((r) => r.map(cell).join(';')).join('\r\n');
}
