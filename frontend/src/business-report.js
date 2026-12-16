const numbers = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 3 });
export const formatValue = (n) => n == null ? '—' : typeof n === 'number' ? numbers.format(n) : n;
export const signed = (n) => (n > 0 ? '+' : '') + formatValue(n);
export const monthLabel = (m) => 'Tháng ' + String(m).padStart(2, '0');
const sites = { cl: 'Cửa Lò', c5: 'Bến số 5', bt: 'Bến Thủy', vp: 'Văn phòng', other: 'Thu nhập khác' };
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
const diff = (a, b) => a == null || b == null ? null : a - b;
const byValue = (idx) => (a, b) => Math.abs(b[idx] || 0) - Math.abs(a[idx] || 0);
const pull = (rows, field) => summary(rows, (r) => r[field]);

export function selectReport(snapshot, period, mode, provisional = false) {
  const {report, adjustments} = snapshot;
  const periods = provisional ? report.provisional : report.months;
  if (!periods?.length) return null;
  const selected = periods.some((m)=>String(m.month)===period) ? period : '';
  const months = periods.filter((m) => !selected || String(m.month) === selected);
  const changes = provisional ? [] : adjustments.filter((a) => a.status === 'approved' && mode === 'posted'
    && months.some((m) => m.month === a.month));
  const stats = months.map((m) => m[mode]);
  const audit = stats.map((s) => s.audit);
  const net = pull(stats, 'net'), vat = pull(stats, 'vat');
  const excel = summary(months, (m) => m.ref?.net), excelTax = summary(months, (m) => m.ref?.vat);
  const days = months.map((m) => monthLabel(m.month));
  const name = days.length === 1 ? days[0] : provisional ? days.join(', ') : days[0] + ' – ' + days.at(-1).slice(-2);
  return {
    report, provisional, periods, changes, mode, months, stats, audit, period:selected, name: name + '/' + report.year,
    net, vat, excel, excelTax, delta: diff(net,excel),
    docs: pull(stats,'docs'), lines: pull(stats,'lines'),
    plus: pull(changes,'net'), taxPlus: pull(changes,'vat'),
    tons: summary(months, (m) => m.ref?.throughput), teu: summary(months, (m) => m.diag?.teu),
    missing: summary(audit, (a) => a.goods['']?.net ?? 0),
  };
}

function table(headers, rows, note, total = null, signs = []) {
  return { headers, rows, note, total, signs };
}

function amountRows(ctx, monthly, combined) {
  const { report, months, stats, mode, changes, net, vat, excel } = ctx;
  const adjust = mode === 'posted';
  function line(name, amount, tax, ref, edits) {
    const change = pull(edits, 'net'), taxChange = pull(edits, 'vat');
    return [name, amount, ref, diff(amount, ref), tax, ...(adjust ? [change, taxChange, amount + change] : []),
      amount + change + tax + taxChange];
  }
  let rows;
  if (monthly) {
    rows = months.map((m) => line(monthLabel(m.month), m[mode].net, m[mode].vat, m.ref.net,
      changes.filter((a) => a.month === m.month)));
  } else {
    const groups = Object.keys(report.labels).sort().map((key) => [key]);
    if (combined && report.labels['001'] && report.labels['002']) {
      groups.splice(0, groups.length, ['001','002'], ...groups.filter(([code]) => !['001','002'].includes(code)));
    }
    if (stats.some((s) => s.unknown)) groups.push(['?']);
    rows = groups.map((codes) => {
      const pieces = stats.flatMap((s) => codes.flatMap((c) => Object.values(s.byCode[c] || {})));
      const code = codes[0];
      const name = codes.length > 1 ? '001 + 002 · Container và bốc xếp'
        : code === '?' ? 'Chưa xác định' : code + ' · ' + report.labels[code];
      const ref = summary(months, (m) => summary(codes, (c) => m.ref.items[c]));
      return line(name, summary(pieces, (r) => r[0]), summary(pieces, (r) => r[1]), ref,
        changes.filter((a) => codes.includes(a.category)));
    });
  }
  const notes = ['Chênh gốc bằng Bravo trước VAT trừ Excel.'];
  if (adjust) notes.push('Chỉ tính đề xuất đã duyệt của bản dữ liệu này. Hai cột cuối đã bao gồm các khoản đã duyệt.');
  else notes.push('Chế độ phát hành chỉ xem số gốc, không áp dụng điều chỉnh.');
  if (!monthly && months.some((m) => m.ref.matrix['001']?.cl === null)) notes.push('Có tháng Excel để trống mã 001 của Cửa Lò. Có thể xem chung mã 001 và 002 để đối chiếu.');
  return table([monthly ? 'Kỳ' : 'Khoản mục','Bravo trước VAT','Excel trước VAT','Chênh gốc','VAT gốc',
    ...(adjust ? ['Điều chỉnh trước VAT','Điều chỉnh VAT','Sau duyệt trước VAT'] : []),'Tổng sau VAT'],
  rows, notes.join(' '), line('Tổng cộng', net, vat, excel, changes), adjust ? [3,5,6] : [3]);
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

function invoiceTons({audit}) {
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
      if (tons == null && field !== 'unknownQty') return null;
      return summary(entries, (g) => g.tonBreakdown?.[field]);
    });
    return [name, tons, ...split];
  }
  const rows = groups.filter(([, entries]) => entries.some((g) => g.tonQty != null || g.tonBreakdown?.unknownQty))
    .map(([name, entries]) => line(name || 'Chưa xác định mặt hàng', entries)).sort(byValue(1));
  const notes = ['Tấn dịch vụ có thể lặp trên một lô hàng. Không dùng tổng này làm sản lượng thông qua.'];
  if (columns.length) {
    notes.push('Nhóm 002 cần xác minh có một dòng bốc xếp qua cầu phù hợp cho cùng chứng từ và mặt hàng. Chưa tách được khi có nhiều dòng phù hợp hoặc chưa rõ xí nghiệp.',
      'Dòng thiếu số lượng được đếm riêng, không quy đổi thành tấn.');
    if (all.some((g) => !g.tonBreakdown)) notes.push('Một số tháng thiếu phân loại. Các tổng chưa đủ căn cứ được để trống.');
  } else if (all.length) notes.push('Bản dữ liệu cũ thiếu phân loại. Cần cập nhật từ Bravo để xem chi tiết.');
  return table(['Mặt hàng Bravo','Tấn dịch vụ', ...columns.map(([, title]) => title)], rows,
    notes.join(' '), rows.length ? line('Tổng cộng', all) : null);
}

function provisionalMonths({months, mode, stats}) {
  const line = (name, entries) => {
    const net = pull(entries,'net'), vat = pull(entries,'vat');
    return [name, pull(entries,'docs'), pull(entries,'lines'), net, vat, net+vat,
      known(entries.flatMap((s) => Object.values(s.audit.goods)), (g) => g.tonQty)];
  };
  return table(['Kỳ','Chứng từ','Dòng','Trước VAT','VAT','Sau VAT','Tấn dịch vụ'],
    months.map((m) => line(monthLabel(m.month), [m[mode]])),
    'Tấn dịch vụ có thể lặp trên một lô hàng. Không dùng tổng này làm sản lượng thông qua.',
    line('Tổng tạm tính', stats));
}

function unitTable({months, stats, net, vat, excel}) {
  const rows = [['cl','c5'],['bt'],['vp'],['other']].map((keys) => {
    const parts = stats.flatMap((s) => Object.values(s.byCode).flatMap((units) => keys.map((k) => units[k]).filter(Boolean)));
    const n = summary(parts,(r) => r[0]), v = summary(parts,(r) => r[1]);
    const e = summary(months,(m) => summary(keys,(k) => m.ref.units[k]));
    return [keys.length > 1 ? 'Cửa Lò gồm Bến số 5' : sites[keys[0]], n, e, diff(n,e), v, n+v];
  });
  return table(['Đơn vị','Bravo trước VAT','Excel trước VAT','Chênh gốc','VAT Bravo','Sau VAT'], rows,
    'Chưa phân bổ tài khoản 711 về từng đơn vị. Bến số 5 được gộp với Cửa Lò vì chưa có mã hóa đơn để tách chính xác.',
    ['Tổng cộng', net, excel, net-excel, vat, net+vat], [3]);
}

function cargoTable({months}) {
  const groups = new Map();
  for (const m of months) for (const row of m.diag?.cargo || []) {
    const key = JSON.stringify([row.name,row.flow]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const sumCargo = (rows) => ['cl','bt','total'].map((k) => known(rows,(r) => r[k]));
  const rows = [...groups.values()].map((group) => [group[0].name, group[0].flow, ...sumCargo(group)]).sort(byValue(4));
  return table(['Mặt hàng','Hướng hàng','Cửa Lò (tấn)','Bến Thủy (tấn)','Tổng (tấn)'], rows,
    'Nguồn Excel sản lượng, phần I. Chỉ cộng dòng chi tiết cùng tên và hướng hàng. Ô thiếu số liệu được giữ trống.',
    rows.length ? ['Tổng chi tiết','',...sumCargo([...groups.values()].flat())] : null);
}

function checkTable(ctx, view) {
  const {months, mode, audit, net, vat, excel, excelTax} = ctx;
  if (view === 'evidence') {
    const rows = [];
    for (const m of months) for (const metric of ['net','vat']) {
      const signals = (m[mode].audit.evidence || []).filter((e) => e.metric === metric);
      if (!signals.length) continue;
      const delta = m[mode][metric]-m.ref[metric], amount = pull(signals,'amount');
      rows.push([monthLabel(m.month) + (metric === 'net' ? ' · Trước VAT' : ' · VAT'),delta,amount,delta-amount,
        signals.map((e) => signed(e.amount) + ' đ · ' + e.label).join(' ')]);
    }
    return table(['Kỳ và chỉ tiêu','Chênh gốc','Cần xác nhận','Còn lại nếu đúng','Căn cứ đối chiếu'], rows,
      'Đây là giả thuyết theo chứng từ và công thức Excel. Các ô C, D, F thuộc trang doanh thu của tháng tương ứng. Không tự động thay đổi số báo cáo.', null, [1,2,3]);
  }
  if (view === 'vat') {
    function tax(name, b, e, items) {
      const only = pull(items,'vatOnly');
      return [name,b,e,b-e,pull(items,'vatOnlyCount'),only,b-e-only];
    }
    return table(['Kỳ','VAT Bravo','VAT Excel','Chênh gốc','CT chỉ thuế','Tiền chỉ thuế','Chênh nếu tách'], months.map((m) =>
      tax(monthLabel(m.month),m[mode].vat,m.ref.vat,[m[mode].audit])),
    'Chứng từ chỉ thuế có tiền trước VAT bằng 0 và thuế khác 0. Cột cuối mô phỏng tách nhóm này ra khỏi số gốc.',
    tax('Tổng cộng',vat,excelTax,audit),[3,6]);
  }
  if (view === 'c5') {
    function compare(name, group) {
      const count = pull(group,'c5Count'), candidates = summary(group,(m) => m[mode].candidates);
      const b = summary(group,(m) => m[mode].candidateNet), e = summary(group,(m) => m.ref.units.c5);
      return [name,count,candidates,count-candidates,b,e,b-e];
    }
    return table(['Kỳ','Dòng dương','Trùng tiền','Chưa ghép','Bravo tạm tính','Excel trước VAT','Chênh tạm tính'],
      months.map((m) => compare(monthLabel(m.month),[m])),
      'Chỉ ghép tạm khi tổng tiền dương sau VAT trùng duy nhất hai bên trong tháng và chứng từ thuộc Cửa Lò. Chưa dùng để tách Bến số 5.', compare('Tổng cộng',months),[6]);
  }
  if (view === 'shifts') {
    const rows = months.flatMap((m) => m[mode].audit.shifts.map((s) => [monthLabel(m.month),sites[s.unit],s.source,s.target,s.net,s.sheet+' · dòng '+s.row])).sort(byValue(4));
    return table(['Kỳ','Đơn vị','Mã Bravo','Mã sổ nhập','Trước VAT','Ví dụ trong sổ'],rows,
      'Chỉ là gợi ý khi trùng duy nhất tổng tiền dương sau VAT và sổ ghi toàn bộ tiền vào một cột dịch vụ. Xác minh hóa đơn trước khi đổi mã.');
  }
  if (view === 'issues') {
    const rows = months.flatMap((m) => [
      ...(m.diag?.warnings || []).map((reason) => [monthLabel(m.month),'Sản lượng','—',null,reason]),
      ...(m.ledger?.issues || []).map(([u,sheet,row,reason]) => [monthLabel(m.month),sites[u],sheet,row,reason]),
    ]);
    return table(['Kỳ','Đơn vị','Trang tính','Dòng','Nội dung'],rows,
      'Cảnh báo lấy từ sổ chi tiết. Đối chiếu cả số hóa đơn và cách tách container khỏi bốc xếp.');
  }
  const rows = months.map((m) => {
    const units = Object.values(m.ledger?.units ?? {});
    const n = units.length ? pull(units, 'net') : null;
    return [monthLabel(m.month),m[mode].net,n,m.ref.net,m[mode].net-m.ref.net,diff(n,m.ref.net),m[mode].audit.matched];
  });
  const n = summary(rows,(r) => r[2]);
  return table(['Kỳ','Bravo','Sổ nhập ước tính','Excel tổng hợp','Bravo − Excel','Sổ − Excel','Trùng tiền'], rows,
    'Tiền trước VAT. Sổ nhập ước tính theo thuế suất từng cột, bỏ trống tổng nếu thiếu phân bổ. Số dòng trùng tiền chỉ dùng để kiểm tra.',
    ['Tổng cộng',net,n,excel,net-excel,diff(n,excel),pull(audit,'matched')],[4,5]);
}

export function businessTable(ctx, view, combined = false) {
  const {months, mode, stats} = ctx;
  if (view === 'invoiceTons') return invoiceTons(ctx);
  if (view === 'goods') return goodsTable(ctx);
  if (ctx.provisional) return provisionalMonths(ctx);
  if (view === 'items' || view === 'months') return amountRows(ctx, view === 'months', combined);
  if (view === 'units') return unitTable(ctx);
  if (view === 'cargo') return cargoTable(ctx);
  if (view === 'throughput') {
    const rows = months.map((m) => [monthLabel(m.month),m.diag?.reportCL,m.diag?.reportBT,m.ref.throughput,m.ref.handling,m.diag?.teu]);
    return table(['Kỳ','Cửa Lò (tấn)','Bến Thủy (tấn)','Thông qua (tấn)','Bốc xếp (tấn)','Container (TEU)'],rows,
      'Sản lượng tổng hợp lấy từ Excel của Phòng Kinh doanh. Bốc xếp và thông qua là hai chỉ tiêu riêng.',
      ['Tổng cộng', ...[1,2,3,4,5].map((i) => summary(rows,(r) => r[i]))]);
  }
  if (view === 'weight') {
    const rows = months.map((m) => {
      const a = m[mode].audit;
      return [monthLabel(m.month),m[mode].docs,a.weights,a.weight,m.ledger?a.weightCompared:null,m.ledger?a.weightEqual:null,m[mode].tonQty];
    });
    return table(['Kỳ','Chứng từ','Có trọng lượng','GrossWeight','So sánh được','Trùng số tấn','Tấn dịch vụ'], rows,
      'GrossWeight chưa được xác nhận đơn vị. Có ' + formatValue(pull(stats,'repeatTons')) + ' chứng từ lặp số tấn cùng mặt hàng ở nhiều dịch vụ. Không dùng hai cột khối lượng này thay sản lượng thông qua.',
      ['Tổng có dữ liệu', ...[1,2,3,4,5,6].map((i) => known(rows,(r) => r[i]))]);
  }
  return checkTable(ctx,view);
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
