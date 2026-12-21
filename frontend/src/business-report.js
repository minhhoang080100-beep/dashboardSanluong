const numbers = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 3 });
export const formatValue = (n) => n == null ? '—' : typeof n === 'number' ? numbers.format(n) : n;
export const signed = (n) => (n > 0 ? '+' : '') + formatValue(n);
export const monthLabel = (m) => 'Tháng ' + String(m).padStart(2, '0');
export const sites = { cl: 'Cửa Lò', bt: 'Bến Thủy', vp: 'Văn phòng', other: 'Thu nhập khác' };
export const invoiceLabels = {
  0: 'Chưa phát hành',
  1: 'Đã phát hành, chưa thanh toán',
  2: 'Đã phát hành, đã thanh toán',
  3: 'Bị điều chỉnh',
  4: 'Đã hủy',
  5: 'Đã phát hành, chưa ký số',
  6: 'Điều chỉnh',
  7: 'Điều chỉnh, chưa ký duyệt',
  8: 'Đã thông báo sai sót',
  9: 'Hủy, chưa ký duyệt',
};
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
const gross = (net, vat) => net == null || vat == null ? null : net + vat;
const sourceAmounts = (parts) => parts.length ? [pull(parts, 0), pull(parts, 1)] : [null, null];
const missingGoods = 'Chưa xác định mặt hàng';
const blankSource = 'Trống tên trên Bravo';

export function monthTons(stats) {
  return known(Object.values(stats.audit.goods), (g) => g.tonQty);
}

export function businessQuarters(report) {
  const stamp = (report.provisionalAsOf || report.asOf)?.match(/(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!stamp || Number(stamp[3]) < report.year) return [];
  const cutoff = Number(stamp[3]) === report.year ? Number(stamp[2]) : 12;
  const present = new Set([...report.months, ...(report.provisional || [])].map(m => m.month));
  const options = [];
  for (let q = 1; q <= 4; q++) {
    const first = q * 3 - 2, last = Math.min(q * 3, cutoff);
    const months = [first, first + 1, first + 2].filter(m => present.has(m));
    if (months.length && months.length === last - first + 1 && months.every((m, i) => m === first + i)) {
      const partial = Number(stamp[3]) === report.year && cutoff === last;
      options.push({value:'Q' + q, number:q, first, last, label:'Quý ' + q + (partial ? ' · Tạm tính' : '')});
    }
  }
  return options;
}

export function businessSelection(snapshot, choice) {
  const {report, can_manage: manage} = snapshot;
  const sameYear = choice?.year === report.year;
  const wanted = String(choice?.month ?? '');
  const present = [...report.months, ...(report.provisional || [])].some((m) => String(m.month) === wanted)
    || businessQuarters(report).some((q) => q.value === wanted);
  const tab = ['overview', 'revenue', 'volume', 'goods', 'invoices', ...(manage ? ['adjustments'] : [])].includes(choice?.tab)
    ? choice.tab : 'overview';
  return {
    tab,
    month: sameYear && present ? wanted : '',
    mode: choice?.mode === 'issued' ? 'issued' : 'posted',
    view: typeof choice?.view === 'string' ? choice.view : '',
    unavailable: Boolean(choice && (!sameYear || (wanted && !present))),
  };
}

export function invoiceCounts(ctx) {
  // Use only the source's issued subset, including issued invoices with blank numbers.
  const issued = ctx.months.map((m) => m.issued);
  const statuses = issued.flatMap((s) => Object.values(s.invoiceStatuses ?? {}));
  return {
    issued: pull(issued, 'docs'),
    missing: issued.some((s) => s.docs && !Object.keys(s.invoiceStatuses ?? {}).length)
      ? null : pull(statuses, 'missingNumbers'),
  };
}

function revenueNotes(stats) {
  const taxMismatch = pull(stats, 'taxMismatch');
  const vatDelta = summary(stats, (s) => s.taxMismatch === 0 ? 0 : s.vatDelta);
  const vatOnlyCount = summary(stats, (s) => s.vatOnlyCount ?? s.audit.vatOnlyCount);
  const vatOnly = summary(stats, (s) => s.vatOnly ?? s.audit.vatOnly);
  const others = stats.flatMap((s) => Object.values(s.byCode).map((units) => units.other).filter(Boolean));
  const warning = taxMismatch > 0
    ? 'Có ' + formatValue(taxMismatch) + ' chứng từ lệch VAT.'
      + (vatDelta == null ? '' : ' Tổng chênh lệch so với VAT đầu chứng từ là ' + signed(vatDelta) + ' đồng.')
      + ' Báo cáo cộng VAT theo từng dòng.'
    : '';
  const notes = [];
  if (others.length) notes.push('Tổng trước VAT có ' + formatValue(pull(others, 0)) + ' đồng thu nhập khác (TK 711).');
  if (vatOnlyCount > 0) notes.push('Trong phạm vi báo cáo, ' + formatValue(vatOnlyCount) + ' chứng từ có tiền trước VAT bằng 0'
    + (vatOnly == null ? ' và phát sinh VAT.' : ', tổng VAT ' + signed(vatOnly) + ' đồng.'));
  return {warning, notes, taxMismatch, vatDelta};
}

export function selectReport(snapshot, period, mode) {
  const {report, adjustments} = snapshot;
  // Older servers returned the last invoices in a second array. Prefer new data on overlap.
  const byMonth = new Map(report.months.map((m) => [m.month, m]));
  for (const m of report.provisional || []) if (!byMonth.has(m.month)) byMonth.set(m.month, m);
  const periods = [...byMonth.values()].sort((a, b) => a.month - b.month);
  if (!periods.length) return null;
  const quarters = businessQuarters(report);
  const quarter = quarters.find((q) => q.value === period);
  const selected = quarter || periods.some((m) => String(m.month) === period) ? period : '';
  const months = periods.filter((m) => quarter
    ? m.month >= quarter.first && m.month <= quarter.last
    : !selected || String(m.month) === selected);
  const changes = adjustments.filter((a) => a.status === 'approved' && mode === 'posted'
    && months.some((m) => m.month === a.month));
  const stats = months.map((m) => m[mode]);
  const audit = stats.map((s) => s.audit);
  const goods = audit.flatMap((a) => Object.values(a.goods));
  const goodsPaths = revenuePaths(snapshot.goods_catalog, stats);
  const missingByMonth = goodsPaths?.missingByMonth ?? audit.map((a) => a.goods[''] ?? null);
  const days = months.map((m) => monthLabel(m.month));
  const name = days.length === 1 ? days[0] : days[0] + ' – ' + days.at(-1).slice(-2);
  return {
    goodsPaths, missingByMonth,
    specRevision: snapshot.spec_revision, historical: snapshot.historical, quarters, quarter,
    report, periods, changes, mode, months, stats, audit, period: selected, name: (quarter ? quarter.label + ' · ' : '') + name + '/' + report.year,
    asOf: report.provisionalAsOf || report.asOf,
    net: pull(stats, 'net'), vat: pull(stats, 'vat'), docs: pull(stats, 'docs'), lines: pull(stats, 'lines'),
    plus: pull(changes, 'net'), taxPlus: pull(changes, 'vat'),
    tons: known(goods, (g) => g.tonQty),
    repeatTons: pull(stats, 'repeatTons'),
    unknownQty: goods.length ? summary(goods, (g) => g.tonBreakdown?.unknownQty) : null,
    hasUnits: goods.some((g) => g.tonByUnit),
    missing: summary(missingByMonth, (g) => g?.net ?? 0),
    missingLines: summary(missingByMonth, (g) => g?.lines ?? 0),
    revenueNotes: revenueNotes(stats),
  };
}

function table(headers, rows, note, total = null, signs = []) {
  return { headers, rows, note, total, signs };
}

function amountRows(ctx, monthly, combined) {
  const { report, months, stats, mode, changes, net, vat } = ctx;
  const adjusted = changes.length > 0;
  function line(name, amount, tax, edits) {
    // No source rows and no adjustment: keep this distinct from a real zero.
    if (amount == null && tax == null && !edits.length) return [name, ...Array(adjusted ? 6 : 3).fill(null)];
    const change = pull(edits, 'net'), taxChange = pull(edits, 'vat');
    const finalNet = (amount ?? 0) + change, finalVat = (tax ?? 0) + taxChange;
    return [name, amount, tax, ...(adjusted ? [change, taxChange, finalNet] : []), finalNet + finalVat];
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
      return line(name, ...sourceAmounts(pieces), changes.filter((a) => codes.includes(a.category)));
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

function validSplit(parts, original) {
  if (!Array.isArray(parts) || !parts.length || parts.some((p) => !p?.group || !p.type
    || !Number.isInteger(p.lines) || p.lines < 1 || (p.tonQty !== null && !Number.isFinite(p.tonQty)))) return false;
  if (['lines','net','vat'].some((key) => pull(parts,key) !== original[key])) return false;
  const tons = known(parts, (p) => p.tonQty);
  return original.tonQty == null ? tons === null : tons !== null && Math.abs(tons - original.tonQty) < 0.001;
}

// A split replaces one name for one month and invoice mode. The source audit
// remains intact for all the other reports, including the service quantities.
function revenuePaths(catalog, stats) {
  if (!catalog?.groups?.length || !Array.isArray(catalog.entries)) return null;
  const pending = new Set(stats.flatMap((s) => Object.keys(s.audit.goods)));
  const primary = catalog.groups;
  const items = [];
  const missingByMonth = stats.map((s) => s.audit.goods[''] ?? null);
  const confirmedBlank = [];
  let namedSupplementedLines = 0;
  for (const {source,group,type} of catalog.entries) {
    if (!pending.delete(source)) continue;
    if (!group || !type) return null;
    const paths = new Map();
    function add(group, type, part) {
      const key = JSON.stringify([group, type]);
      if (!paths.has(key)) paths.set(key, {source, group, type, parts: []});
      paths.get(key).parts.push(part);
    }
    for (const [index, {audit, goods_splits: splits}] of stats.entries()) {
      if (!Object.hasOwn(audit.goods, source)) continue;
      const original = audit.goods[source];
      if (!splits || !Object.hasOwn(splits, source)) {
        add(group, type, original);
        continue;
      }
      const parts = splits[source];
      if (!validSplit(parts, original)) return null;
      if (source === '') {
        // A complete confirmation has no residual. Never fall back to the
        // original blank-name amount or its per-site quantities in that case.
        const rest = parts.filter((p) => p.group === missingGoods);
        if (rest.length > 1 || parts.some((p) => (p.group === missingGoods) !== (p.type === missingGoods))) return null;
        missingByMonth[index] = rest[0] ?? null;
        confirmedBlank.push(...parts.filter((p) => p.group !== missingGoods));
      }
      for (const part of parts) {
        add(part.group, part.type, part);
        if (source && primary.includes(part.group)) namedSupplementedLines += part.lines;
      }
    }
    items.push(...paths.values());
  }
  // Do not drop a newly introduced label if the server is running older code.
  if (pending.size) return null;
  const selected = items.filter((i)=>primary.includes(i.group)).flatMap((i)=>i.parts);
  const review = items.filter((i)=>i.group==='Chờ xác nhận').flatMap((i)=>i.parts);
  const missingSupplementedLines = pull(confirmedBlank, 'lines');
  return {
    items, primary, types: catalog.types || {}, missingByMonth, confirmedBlank,
    namedSupplementedLines, missingSupplementedLines,
    supplementedLines: namedSupplementedLines + missingSupplementedLines,
    assigned: pull(selected, 'net'), assignedLines: pull(selected, 'lines'),
    review: pull(review, 'net'), reviewLines: pull(review, 'lines'),
  };
}

function revenueBreakdown(ctx, view, filter = {}) {
  const {items,primary,types,namedSupplementedLines} = ctx.goodsPaths;
  const filtered = items.filter((i)=> (!filter.group || i.group === filter.group)
    && (!filter.kind || i.type === filter.kind));
  const headers = view==='groups' ? ['Nhóm hàng'] : view==='types'
    ? ['Loại hàng','Nhóm hàng'] : ['Tên Bravo','Nhóm hàng','Loại hàng'];
  const buckets = new Map();
  function add(labels, parts) {
    const key = JSON.stringify(labels);
    if (!buckets.has(key)) buckets.set(key,{labels, parts:[]});
    buckets.get(key).parts.push(...parts);
  }
  if (view==='groups') for (const name of primary) add([name], []);
  if (view==='types') {
    const groups = new Set([...primary,...filtered.map((i)=>i.group)]);
    for (const name of groups) {
      if (filter.group && name!==filter.group) continue;
      for (const kind of types[name] || []) add([kind,name], []);
      for (const i of filtered) if (i.group===name) add([i.type,name], i.parts);
    }
  } else {
    for (const {source,group,type,parts} of filtered) {
      const sourceLabel = source || (group === missingGoods ? missingGoods : blankSource);
      add(view==='groups' ? [group] : [sourceLabel,group,type], parts);
    }
  }
  function line(labels, parts) {
    if (!parts.length) return [...labels,null,null,null,null,null];
    const net = pull(parts,'net'), vat = pull(parts,'vat');
    return [...labels,pull(parts,'lines'),net,vat,gross(net,vat),known(parts,(g)=>g.tonQty)];
  }
  const rows = [...buckets.values()].map(({labels,parts})=>line(labels,parts));
  const labels = [filter.group ? 'Cộng phần đang xem' : 'Tổng cộng',...headers.slice(1).map(()=>'')];
  const total = filter.group ? line(labels,filtered.flatMap((i)=>i.parts))
    : [...labels,ctx.lines,ctx.net,ctx.vat,gross(ctx.net,ctx.vat),ctx.tons];
  const scope = filter.group ? 'Tổng chỉ gồm phần đang xem. Thông tin phân loại sau đây áp dụng cho toàn kỳ. ' : '';
  const supplemented = namedSupplementedLines
    ? formatValue(namedSupplementedLines) + ' dòng đã được bổ sung quy cách trong kỳ. ' : '';
  return table([...headers,'Dòng','Trước VAT','VAT','Sau VAT','Tấn dịch vụ'],rows,
    'Số gốc Bravo, chưa cộng điều chỉnh theo khoản mục. Dấu gạch ngang chỉ số liệu chưa có. '
    + 'Mỗi dòng chỉ tính một lần. Tấn dịch vụ có thể lặp giữa các công đoạn. '+scope+supplemented+cargoNote(ctx),total);
}

function cargoNote({stats, goodsPaths, missingByMonth, missing, missingLines}) {
  const reviews = stats.map((s) => s.cargoReview).filter(Boolean);
  const confirmed = goodsPaths?.confirmedBlank ?? [];
  if (!reviews.length && !confirmed.length) {
    return 'Số gốc theo danh mục Bravo.' + (missingLines
      ? ' ' + formatValue(missingLines) + ' dòng chưa gắn mặt hàng, tổng trước VAT ' + formatValue(missing) + ' đồng.' : '');
  }
  // These are subsets of audit.goods, never additional rows in the report.
  const notes = [];
  function describe(entries, label) {
    const count = pull(entries, 'lines');
    if (!count) return;
    const tons = known(entries, (g) => g.tonQty);
    notes.push(formatValue(count) + ' dòng ' + label + ' (' + formatValue(pull(entries, 'net'))
      + ' đồng trước VAT, ' + formatValue(pull(entries, 'vat')) + ' đồng VAT'
      + (tons == null ? '' : ', ' + formatValue(tons) + ' tấn dịch vụ') + ').');
  }
  describe(reviews.map((r) => r.alias), 'nhận diện theo mã ngoài danh mục');
  describe(reviews.map((r) => r.inferred), 'suy ra từ mô tả hoặc mã dịch vụ');
  describe(reviews.map((r) => r.service), 'dịch vụ không gắn mặt hàng như phí cầu bến, buộc cởi dây hoặc thuê văn phòng');
  describe(confirmed, 'được nhân viên phân loại khi Bravo trống tên mặt hàng');
  describe(missingByMonth.filter(Boolean), 'chưa xác định mặt hàng');
  if (!notes.length) return 'Số gốc theo danh mục Bravo.';
  if (reviews.length && reviews.length < stats.length) {
    notes.unshift('Chỉ có chi tiết cách phân loại cho ' + reviews.length + '/' + stats.length
      + ' tháng. Số dòng chưa xác định tính cho cả kỳ.');
  }
  notes.unshift('Các dòng sau đã được tính trong bảng.');
  if (!missingLines) notes.push('Không còn dòng chưa xác định mặt hàng.');
  return notes.join(' ');
}

function goodsTable(ctx) {
  const {audit, lines, net, vat, tons} = ctx;
  const unnamed = ctx.goodsPaths?.missingSupplementedLines ? blankSource : missingGoods;
  const rows = groupGoods(audit).map(([key, grouped]) => {
    const n = pull(grouped, 'net'), v = pull(grouped, 'vat');
    return [key || unnamed, pull(grouped, 'lines'), n, v, gross(n, v), known(grouped,(g) => g.tonQty)];
  }).sort(byValue(2));
  return table(['Mặt hàng và dịch vụ Bravo','Dòng','Trước VAT','VAT','Sau VAT','Tấn dịch vụ'], rows,
    cargoNote(ctx) + ' Tấn dịch vụ có thể lặp qua nhiều dịch vụ của một lô hàng.',
    ['Tổng cộng', lines, net, vat, gross(net, vat), tons]);
}

function cargoIssues({months, mode, missingByMonth: groups, missing, missingLines}) {
  const values = groups.filter((g) => g?.lines);
  const rows = months.flatMap((m, index) => {
    const g = groups[index];
    return g?.lines ? [[monthLabel(m.month), g.lines, g.net, g.vat, gross(g.net, g.vat), g.tonQty]] : [];
  });
  const vat = pull(values, 'vat');
  return table(['Tháng', 'Dòng', 'Trước VAT', 'VAT', 'Sau VAT', 'Tấn dịch vụ'], rows,
    'Các dòng ' + (mode === 'issued' ? 'đã phát hành' : 'đã hạch toán')
    + ' chưa đủ thông tin để gắn mặt hàng. Số tiền đã nằm trong tổng Bravo. Dấu gạch ngang là chưa ghi nhận số tấn.',
    rows.length ? ['Tổng cộng', missingLines, missing, vat, gross(missing, vat), known(values, (g) => g.tonQty)] : null);
}

function cargoMethods(ctx) {
  const review = ctx.stats.map((s) => s.cargoReview).filter(Boolean);
  const breakdown = [
    ['Khớp mã ngoài danh mục', review.map((r) => r.alias)],
    ['Suy ra từ diễn giải hoặc mã dịch vụ', review.map((r) => r.inferred)],
    ['Dịch vụ không gắn mặt hàng', review.map((r) => r.service)],
    ['Nhân viên phân loại dòng trống tên trên Bravo', ctx.goodsPaths?.confirmedBlank ?? []],
    [missingGoods, ctx.missingByMonth.filter(Boolean)],
  ];
  const rows = breakdown.filter(([, parts]) => parts.length).map(([name, parts]) => {
    const net = pull(parts, 'net'), vat = pull(parts, 'vat');
    return [name, pull(parts, 'lines'), net, vat, gross(net, vat), known(parts, (p) => p.tonQty)];
  });
  return table(['Cách phân loại', 'Dòng', 'Trước VAT', 'VAT', 'Sau VAT', 'Tấn dịch vụ'], rows,
    'Chỉ gồm những dòng cần phân loại thêm, đã nằm trong tổng Bravo. ' + cargoNote(ctx));
}

function statusTable({stats, months}) {
  const groups = new Map();
  for (const item of stats) {
    // Older snapshots carry only the month total. Keep it separate from unknown source codes.
    const entries = Object.entries(item.invoiceStatuses ?? {});
    if (!entries.length && item.docs) entries.push([null, item]);
    for (const [code, values] of entries) {
      if (!groups.has(code)) groups.set(code, []);
      groups.get(code).push(values);
    }
  }
  function line(label, entries) {
    const net = pull(entries, 'net'), vat = pull(entries, 'vat');
    return [label, pull(entries, 'docs'), pull(entries, 'missingNumbers'), pull(entries, 'lines'), net, vat, gross(net, vat)];
  }
  const rank = (code) => code != null && /^\d+$/.test(code) ? Number(code) : Number.MAX_SAFE_INTEGER;
  const codes = [...groups.keys()].sort((a,b) => rank(a) - rank(b));
  const rows = codes.map((code) => {
    const label = code == null ? 'Chưa có dữ liệu trạng thái'
      : code + ' · ' + (Object.hasOwn(invoiceLabels, code) ? invoiceLabels[code] : 'Chưa xác định');
    return line(label, groups.get(code));
  });
  const issued = months.flatMap((m) => Object.values(m.issued.invoiceStatuses ?? {}));
  const missing = pull(issued, 'missingNumbers'), matches = pull(issued, 'matchingReferences');
  let note = 'Bravo xác định trạng thái phát hành theo mã trạng thái, kể cả khi ô số hóa đơn điện tử (HĐĐT) còn trống.';
  if (groups.has(null)) {
    note += ' Một số tháng chưa lưu chi tiết trạng thái. Chưa xác định được tổng số chứng từ trống số HĐĐT.';
  } else if (missing > 0 && matches != null) {
    note += ' Trong ' + formatValue(missing) + ' chứng từ đã phát hành trống số HĐĐT, '
      + formatValue(matches) + ' có số chứng từ trùng số đính kèm.';
    if (matches < missing) note += ' Cần kiểm tra thêm ' + formatValue(missing - matches) + ' chứng từ còn lại.';
  }
  return table(['Trạng thái hóa đơn','Số chứng từ','Trống số HĐĐT','Số dòng','Trước VAT','VAT','Sau VAT'],
    rows, note, line('Tổng cộng', [...groups.values()].flat()));
}

function tonNote(goodsPaths) {
  const source = goodsPaths?.missingSupplementedLines
    ? 'Bảng tấn giữ nguyên phân loại gốc của Bravo. Xem phần nhân viên đã bổ sung ở doanh thu mặt hàng. ' : '';
  return source + 'Tấn dịch vụ có thể lặp trên một lô hàng. Không dùng tổng này làm sản lượng thông qua.';
}

function invoiceTons({audit, months, goodsPaths}, monthly) {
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
  const notes = [tonNote(goodsPaths)];
  if (columns.length) {
    notes.push('Nhóm 002 cần xác minh có một dòng bốc xếp qua cầu phù hợp cho cùng chứng từ và mặt hàng. Chưa tách được khi có nhiều dòng phù hợp hoặc chưa rõ xí nghiệp.',
      'Cột “Thiếu mặt hàng” đã loại các dòng thuộc cột điều chỉnh. Dòng thiếu số lượng được đếm riêng, không quy đổi thành tấn.');
    if (all.some((g) => !g.tonBreakdown)) notes.push('Một số tháng thiếu phân loại. Các tổng chưa đủ căn cứ được để trống.');
  } else if (all.length) notes.push('Bản dữ liệu cũ thiếu phân loại. Cần cập nhật từ Bravo để xem chi tiết.');
  return table([monthly ? 'Tháng' : 'Mặt hàng Bravo','Tấn dịch vụ', ...columns.map(([, title]) => title)], rows,
    notes.join(' '), rows.length ? line('Tổng cộng', all) : null);
}

function unitTons({audit, goodsPaths}) {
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
    tonNote(goodsPaths) + ' Dấu gạch ngang biểu thị chưa có số lượng xác định. Cửa Lò bao gồm Bến số 5.',
    rows.length ? line('Tổng cộng', groups.flatMap(([, entries]) => entries)) : null);
}

function unitTable({stats, net, vat}) {
  const rows = Object.entries(sites).map(([key,label]) => {
    const keys = key === 'cl' ? ['cl','c5'] : [key];
    const parts = stats.flatMap((s) => Object.values(s.byCode).flatMap((units) => keys.map((k) => units[k]).filter(Boolean)));
    const [n,v] = sourceAmounts(parts);
    return [label, n, v, gross(n, v)];
  });
  return table(['Đơn vị','Bravo trước VAT','VAT gốc','Tổng sau VAT'], rows,
    'Số gốc theo tài khoản Bravo. Cửa Lò bao gồm Bến số 5. Thu nhập khác chưa phân bổ cho từng đơn vị.',
    ['Tổng cộng', net, vat, gross(net, vat)]);
}

export function businessTable(ctx, view, combined = false, filter = {}) {
  if (view === 'invoiceTons' || view === 'monthlyTons') return invoiceTons(ctx, view === 'monthlyTons');
  if (view === 'unitTons') return unitTons(ctx);
  let model;
  if (['groups','types','sources'].includes(view) && ctx.goodsPaths) model = revenueBreakdown(ctx, view, filter);
  else if (['goods','groups','types','sources'].includes(view)) model = goodsTable(ctx);
  else if (view === 'missing') model = cargoIssues(ctx);
  else if (view === 'methods') model = cargoMethods(ctx);
  else if (view === 'items' || view === 'months') model = amountRows(ctx, view === 'months', combined);
  else if (view === 'units') model = unitTable(ctx);
  else if (view === 'statuses') model = statusTable(ctx);
  else throw new Error('Bảng báo cáo Kinh doanh không tồn tại.');
  model.note = [model.note, ...ctx.revenueNotes.notes].join(' ');
  return {...model, warning: ctx.revenueNotes.warning};
}

export function workbookPath({mode, period, report, specRevision, quarter, historical}) {
  const query = new URLSearchParams({mode, month: quarter ? '0' : period || '0', report_id: report.report_id});
  if (quarter) query.set('quarter',quarter.number);
  if (historical) query.set('year',report.year);
  if (specRevision) query.set('spec_revision',specRevision);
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
  const rows = [meta, model.headers, ...model.rows, ...(model.total ? [model.total] : []),
    ...(model.warning ? [[model.warning]] : []), [model.note]];
  return '\uFEFF' + rows.map((r) => r.map(cell).join(';')).join('\r\n');
}
