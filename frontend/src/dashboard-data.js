import { validateVoyageList } from './voyage-data.js';
import { fetchReportResponse } from './report-request.js';
import { BERTH_RULE_VERSION, isProductionScope, productionScopeLabel } from './production-scope.js';

export const TERMINALS = { all: 'Toàn công ty', cua_lo: 'Xí nghiệp Cửa Lò', ben_thuy: 'Xí nghiệp Bến Thủy' };
export const TIMEZONE = 'Asia/Ho_Chi_Minh';
export const COMPARISONS = { previous_period: 'Kỳ liền trước', previous_year: 'Cùng kỳ năm trước' };
export const comparisonMode = (filters) => filters?.comparison === undefined ? 'previous_period' : filters.comparison;
const validComparison = (value) => typeof value === 'string' && Object.hasOwn(COMPARISONS, value);

export function withComparison(filters, comparison = 'previous_period') {
  const next = { ...filters };
  delete next.comparison;
  if (comparison !== 'previous_period') next.comparison = comparison;
  return next;
}

export function comparisonDates(filters) {
  const start = calendarDay(filters?.start_date), end = calendarDay(filters?.end_date);
  const mode = comparisonMode(filters);
  if (!start || !end || start > end || !validComparison(mode)) return null;
  if (mode === 'previous_period') {
    const days = (end - start) / 86400000 + 1;
    return { start_date: new Date(start.getTime() - days * 86400000).toISOString().slice(0, 10), end_date: new Date(start.getTime() - 86400000).toISOString().slice(0, 10) };
  }
  const previousYear = (day) => {
    const year = day.getUTCFullYear() - 1, month = day.getUTCMonth();
    const lastDay = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    return new Date(Date.UTC(year, month, Math.min(day.getUTCDate(), lastDay))).toISOString().slice(0, 10);
  };
  return { start_date: previousYear(start), end_date: previousYear(end) };
}

export function todayInVietnam(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: TIMEZONE, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(now);
  const get = (type) => parts.find((part) => part.type === type).value;
  return `${get('year')}-${get('month')}-${get('day')}`;
}

function calendarDay(day) {
  if (typeof day !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(day) || day < '1900-01-01') return null;
  const date = new Date(`${day}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day ? date : null;
}

export function isoWeekValue(day) {
  const thursday = calendarDay(day);
  if (!thursday) return '';
  // Calendar days already use Vietnam's date. UTC arithmetic avoids the
  // device timezone and DST changing the Monday/Sunday boundaries.
  thursday.setUTCDate(thursday.getUTCDate() + 4 - (thursday.getUTCDay() || 7));
  const year = thursday.getUTCFullYear();
  if (year < 1900 || year > 9999) return '';
  const week = Math.ceil(((thursday - Date.UTC(year, 0, 1)) / 86400000 + 1) / 7);
  return `${year}-W${String(week).padStart(2, '0')}`;
}

export function weekDates(value, today = todayInVietnam()) {
  const currentDay = calendarDay(today);
  const match = typeof value === 'string' && /^(\d{4})-W(0[1-9]|[1-4]\d|5[0-3])$/.exec(value);
  if (!currentDay || !match || Number(match[1]) < 1900) return null;
  // January 4 always belongs to ISO week 1. Validate the resulting week again
  // because only some years have a week 53.
  const monday = new Date(Date.UTC(Number(match[1]), 0, 4));
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7 + (Number(match[2]) - 1) * 7);
  const start_date = monday.toISOString().slice(0, 10);
  if (isoWeekValue(start_date) !== value || start_date > today) return null;
  const sunday = new Date(monday);
  sunday.setUTCDate(sunday.getUTCDate() + 6);
  return { start_date, end_date: sunday > currentDay ? today : sunday.toISOString().slice(0, 10) };
}

export function presetDates(preset, today = todayInVietnam(), year = Number(today.slice(0, 4))) {
  if (preset === 'week' || preset === 'previous-week') {
    const day = calendarDay(today);
    if (!day) return null;
    if (preset === 'previous-week') day.setUTCDate(day.getUTCDate() - 7);
    return weekDates(isoWeekValue(day.toISOString().slice(0, 10)), today);
  }
  if (preset.startsWith('quarter-')) {
    const quarter = Number(preset.slice(8));
    const selectedYear = Number(year);
    if (!Number.isInteger(quarter) || quarter < 1 || quarter > 4 || !Number.isInteger(selectedYear) || selectedYear < 2000 || selectedYear > 2099) return null;
    const start_date = `${selectedYear}-${String((quarter - 1) * 3 + 1).padStart(2, '0')}-01`;
    if (start_date > today) return null;
    const quarterEnd = new Date(Date.UTC(selectedYear, quarter * 3, 0)).toISOString().slice(0, 10);
    return { start_date, end_date: quarterEnd < today ? quarterEnd : today };
  }
  if (preset === 'today') return { start_date: today, end_date: today };
  if (preset === 'yesterday') {
    const previous = new Date(`${today}T00:00:00Z`);
    previous.setUTCDate(previous.getUTCDate() - 1);
    const day = previous.toISOString().slice(0, 10);
    return { start_date: day, end_date: day };
  }
  if (preset === 'year') return { start_date: `${today.slice(0, 4)}-01-01`, end_date: today };
  if (preset === 'previous') {
    const lastDay = new Date(`${today.slice(0, 7)}-01T00:00:00Z`);
    lastDay.setUTCDate(0);
    const end_date = lastDay.toISOString().slice(0, 10);
    return { start_date: `${end_date.slice(0, 7)}-01`, end_date };
  }
  return { start_date: `${today.slice(0, 7)}-01`, end_date: today };
}

export function validateFilters(filters, today = todayInVietnam()) {
  for (const value of [filters.start_date, filters.end_date]) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '') || !Number.isFinite(Date.parse(`${value}T00:00:00Z`)) || new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) !== value) return 'Vui lòng chọn ngày bắt đầu và ngày kết thúc hợp lệ.';
  }
  if (filters.start_date > filters.end_date) return 'Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.';
  if (filters.end_date > today) return 'Ngày kết thúc không được lớn hơn ngày hiện tại.';
  if ((Date.parse(filters.end_date) - Date.parse(filters.start_date)) / 86400000 + 1 > 366) return 'Vui lòng chọn khoảng thời gian tối đa 366 ngày.';
  if (!Object.hasOwn(TERMINALS, filters.terminal)) return 'Vui lòng chọn xí nghiệp hợp lệ.';
  if (!isProductionScope(filters.production_scope)) return 'Vui lòng chọn phạm vi sản lượng hợp lệ.';
  if (!validComparison(comparisonMode(filters))) return 'Vui lòng chọn kỳ so sánh hợp lệ.';
  return '';
}

export function dashboardRequestTimeout(filters) {
  const dates = [filters?.start_date, filters?.end_date];
  for (const value of dates) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)
      || !Number.isFinite(Date.parse(`${value}T00:00:00Z`))
      || new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) !== value) return 45000;
  }
  const days = (Date.parse(dates[1]) - Date.parse(dates[0])) / 86400000 + 1;
  return days > 92 && days <= 366 ? 90000 : 45000;
}

export const isNumber = (value) => typeof value === 'number' && Number.isFinite(value);
export const formatNumber = (value, digits = 3) => isNumber(value) ? value.toLocaleString('vi-VN', { maximumFractionDigits: digits }) : '—';
export function ratioAvailability(values, total, hasSignedInput = false, tonnageStatus) {
  if (hasSignedInput || values.some((value) => isNumber(value) && value < 0)) return { available: false, reason: 'Không tính tỷ trọng với dữ liệu điều chỉnh.' };
  if (tonnageStatus === 'unavailable' || !isNumber(total) || total <= 0 || values.some((value) => !isNumber(value) || value > total)) return { available: false, reason: 'Không tính tỷ trọng khi tổng hoặc số liệu thành phần chưa đủ cơ sở.' };
  return { available: true, reason: '', label: tonnageStatus === 'partial' ? 'Tỷ trọng tạm tính trên số tấn đã ghi nhận' : 'Tỷ trọng trên tổng tấn' };
}
export const TEU_NOTE = 'TEU chỉ tính các mã container đã nhận diện. Cần đối chiếu riêng với MISBI để xác nhận số liệu.';
export const REVIEW_ISSUES = {
  over_dwt: 'Vượt trọng tải tàu (DWT)',
  missing_weight: 'Có số lượng, trống khối lượng',
  zero_weight: 'Có số lượng, khối lượng bằng 0',
  unknown_unit: 'Chưa có quy đổi sang tấn',
  unknown_size: 'Chưa rõ cỡ container',
  invalid_quantity_unit: 'Đơn vị chưa phù hợp để tính TEU',
  missing_quantity: 'Thiếu số lượng container',
  unknown_customer: 'Chưa rõ khách hàng',
  negative: 'Giá trị âm',
};
export function filterReviewRows(rows, issue, query) {
  const normalize = (text) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[đĐ]/g, 'd').toLowerCase();
  const tokens = normalize(query).trim().split(/\s+/).filter(Boolean);
  return rows.filter((row) => {
    if (issue !== 'all' && !row.issues.includes(issue)) return false;
    if (!tokens.length) return true;
    const text = normalize([row.operation_code, row.id, row.terminal_name, row.cargo_name, row.voyage_id, row.operation_day, formatDate(row.operation_day)].join(' '));
    return tokens.every((token) => text.includes(token));
  });
}

function validateReview(review, filters, fail) {
  if (!review || !Number.isInteger(review.total) || review.total < 0 || !Array.isArray(review.rows)
    || review.rows.length > review.total || review.truncated !== (review.rows.length < review.total)
    || !review.counts || typeof review.counts !== 'object' || Array.isArray(review.counts)
    || Object.entries(review.counts).some(([issue, count]) => !Object.hasOwn(REVIEW_ISSUES, issue) || !Number.isInteger(count) || count < 0 || count > review.total)
    || (review.counts.over_dwt > 0 && !isNumber(review.over_dwt_tonnage))) fail();
  const keys = new Set();
  const observed = {};
  for (const row of review.rows) {
    if (!row || !['cua_lo', 'ben_thuy'].includes(row.terminal_id) || (filters.terminal !== 'all' && row.terminal_id !== filters.terminal)
      || !calendarDay(row.operation_day) || row.operation_day < filters.start_date || row.operation_day > filters.end_date
      || !['string', 'number'].includes(typeof row.id) || !String(row.id).trim()
      || ['terminal_name', 'cargo_name', 'unit_code'].some((key) => typeof row[key] !== 'string')
      || ['operation_code', 'unit_id', 'voyage_id'].some((key) => row[key] != null && !['string', 'number'].includes(typeof row[key]))
      || (row.quantity_unit != null && typeof row.quantity_unit !== 'string')
      || (row.review_note != null && typeof row.review_note !== 'string')
      || ['native_weight', 'tonnage', 'vessel_dwt', 'quantity'].some((key) => row[key] !== null && !isNumber(row[key]))
      || !Array.isArray(row.issues) || !row.issues.length || new Set(row.issues).size !== row.issues.length) fail();
    for (const issue of row.issues) {
      if (typeof issue !== 'string' || !Object.hasOwn(review.counts, issue)) fail();
      observed[issue] = (observed[issue] || 0) + 1;
    }
    const key = `${row.terminal_id}/${row.id}`;
    if (keys.has(key)) fail();
    keys.add(key);
  }
  for (const [issue, count] of Object.entries(review.counts)) {
    const shown = observed[issue] || 0;
    if (shown > count || count - shown > review.total - review.rows.length) fail();
  }
}
export function isCurrentDayPeriod(filters, today = todayInVietnam()) {
  return filters.start_date <= today && filters.end_date === today;
}
export const formatDate = (value) => /^\d{4}-\d{2}-\d{2}$/.test(value || '') ? value.split('-').reverse().join('/') : 'Chưa có dữ liệu';
export function formatTimestamp(value) {
  if (!value) return 'Chưa có dữ liệu';
  if (typeof value !== 'string') return 'Chưa xác định';
  // SQL operation times without an offset are Vietnam local time.
  const withZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value.replace(' ', 'T')}+07:00`;
  const date = new Date(withZone);
  return Number.isNaN(date.getTime()) ? 'Chưa xác định' : date.toLocaleString('vi-VN', { timeZone: TIMEZONE, hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric', hour12: false });
}

export function validateDashboard(data, filters) {
  const fail = () => { throw new Error('Dữ liệu trả về chưa đúng cấu trúc báo cáo. Vui lòng thử lại hoặc liên hệ bộ phận CNTT.'); };
  if (!data || !data.overview || !data.meta || !['ok', 'empty'].includes(data.meta.status)) fail();
  if (data.meta.unclassified_rows !== undefined &&
      (!Number.isSafeInteger(data.meta.unclassified_rows) || data.meta.unclassified_rows < 0)) fail();
  for (const [key, statusKey] of [['total_tonnage', 'tonnage_status'], ['total_teu', 'teu_status']]) {
    if (!isNumber(data.overview[key]) && !(data.overview[key] === null && data.overview[statusKey] === 'unavailable')) fail();
    if (data.overview[statusKey] !== undefined && !['ready', 'partial', 'unavailable', 'empty'].includes(data.overview[statusKey])) fail();
  }
  for (const key of ['vessel_calls', 'record_count']) if (!isNumber(data.overview[key])) fail();
  validateVoyageList(data.voyages, data.overview.vessel_calls, filters);
  const arrays = { cargo: ['name', 'tonnage', 'value'], history: ['date', 'tonnage', 'teu'], terminals: ['name', 'tonnage', 'teu'], directions: ['name', 'tonnage', 'value'], customers: ['name', 'volume'] };
  if (data.daily_history !== undefined) arrays.daily_history = ['date', 'tonnage', 'teu'];
  for (const [key, fields] of Object.entries(arrays)) {
    if (!Array.isArray(data[key])) fail();
    for (const row of data[key]) {
      if (!row || fields.some((field) => ['name', 'date'].includes(field) ? typeof row[field] !== 'string' : row[field] !== null && !isNumber(row[field]))) fail();
    }
  }
  if (!isProductionScope(filters.production_scope) || data.meta.berth_rule_version !== BERTH_RULE_VERSION) fail();
  for (const key of ['start_date', 'end_date', 'terminal', 'production_scope']) if (data.meta.filters?.[key] !== filters[key]) fail();
  const comparison = comparisonMode(filters);
  if (!validComparison(comparison) || comparisonMode(data.meta.filters) !== comparison) fail();
  if (!Array.isArray(data.meta.warnings) || data.meta.warnings.some((warning) => typeof warning !== 'string')) fail();
  if (data.meta.review !== undefined) validateReview(data.meta.review, filters, fail);
  if (data.meta.sources !== undefined && (!Array.isArray(data.meta.sources) || data.meta.sources.some((source) => !source || typeof source.name !== 'string'))) fail();
  for (const source of data.meta.sources || []) {
    for (const key of ['latest_operation_at', 'latest_selected_operation_at']) if (source[key] != null && typeof source[key] !== 'string') fail();
  }
  for (const row of data.customers) if (row.terminal_name != null && typeof row.terminal_name !== 'string') fail();
  if (data.native_units !== undefined) {
    if (!Array.isArray(data.native_units)) fail();
    for (const row of data.native_units) {
      if (!row || typeof row.terminal_name !== 'string' || typeof row.unit_name !== 'string' || typeof row.unit_code !== 'string' || (row.value !== null && !isNumber(row.value)) || !isNumber(row.record_count)) fail();
      if (row.unit_id != null && !['string', 'number'].includes(typeof row.unit_id)) fail();
      if (row.status !== undefined && !['ready', 'partial', 'unavailable', 'empty'].includes(row.status)) fail();
    }
  }
  for (const key of ['generated_at', 'source_read_at']) if (data.meta[key] != null && typeof data.meta[key] !== 'string') fail();
  if (data.meta.previous_period !== undefined) {
    const previous = data.meta.previous_period;
    if (!previous || typeof previous !== 'object') fail();
    for (const key of ['start_date', 'end_date', 'label']) if (previous[key] != null && typeof previous[key] !== 'string') fail();
    if (previous.mode !== undefined && previous.mode !== comparison) fail();
  }
  if (comparison !== 'previous_period') {
    const expected = comparisonDates(filters), previous = data.meta.previous_period;
    if (!expected || !previous || previous.mode !== comparison
      || previous.start_date !== expected.start_date || previous.end_date !== expected.end_date) fail();
  }
  for (const key of ['definitions', 'unavailable']) {
    if (data.meta[key] !== undefined && (!data.meta[key] || typeof data.meta[key] !== 'object' || Object.values(data.meta[key]).some((value) => typeof value !== 'string'))) fail();
  }
  return data;
}

export async function fetchDashboard(filters, { signal, fetcher = fetch, baseUrl = '/api', refresh = false } = {}) {
  const response = await fetchReportResponse(`${baseUrl.replace(/\/+$/, '')}/dashboard?${new URLSearchParams({ ...filters, ...(refresh ? { refresh: 'true' } : {}) })}`, { signal, fetcher });
  if (!response.ok) {
    if (response.status === 503) throw new Error('Tạm thời không thể truy vấn dữ liệu sản xuất. Vui lòng tải lại hoặc liên hệ bộ phận CNTT.');
    if (response.status === 400 || response.status === 422) throw new Error('Bộ lọc chưa được máy chủ chấp nhận. Hãy kiểm tra khoảng ngày và xí nghiệp.');
    throw new Error(`Không tải được báo cáo (HTTP ${response.status}). Vui lòng thử lại.`);
  }
  return validateDashboard(await response.json(), filters);
}

// React Fast Refresh can retain a successful payload fetched before a schema change.
// Revalidate retained state as well as network responses before any panel or CSV uses it.
export function dashboardResourceView(resource, filters) {
  if (resource.key !== JSON.stringify(filters) || resource.status === 'loading') return { status: 'loading', data: null, error: '' };
  if (['success', 'refreshing', 'stale'].includes(resource.status)) {
    try {
      return { status: resource.status, data: validateDashboard(resource.data, filters), error: resource.status === 'stale' ? resource.error : '' };
    } catch (failure) {
      return { status: 'recovering', data: null, error: failure.message };
    }
  }
  return { status: 'error', data: null, error: resource.error };
}

export function csvCell(value) {
  const text = String(value ?? '');
  // Excel may interpret names as formulas even when the CSV field is quoted.
  const isFormulaText = typeof value !== 'number' && (/^[\s\uFEFF]*[=+@-]/.test(text) || /^[\t\r\n]/.test(text));
  const safe = isFormulaText ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

function reviewCsvRows(review) {
  if (!review?.total) return [];
  return [
    [], ['PHIẾU CẦN ĐỐI CHIẾU'], ['Tổng số phiếu', review.total, 'Số phiếu có trong tệp', review.rows.length],
    ...(review.truncated ? [['Danh sách đã rút gọn. Chọn kỳ ngắn hơn hoặc từng xí nghiệp để xem thêm phiếu.']] : []),
    ...(review.counts.over_dwt ? [['Tấn của các phiếu vượt DWT đã tính trong tổng', review.over_dwt_tonnage]] : []),
    ['Một phiếu có thể cần đối chiếu nhiều mục.'],
    ...Object.entries(review.counts).map(([issue, count]) => [REVIEW_ISSUES[issue], count]),
    ['Ngày ca', 'Xí nghiệp', 'Mã phiếu', 'ID phiếu', 'ID chuyến', 'Mặt hàng', 'Số lượng', 'Đơn vị số lượng', 'Khối lượng nguồn', 'Đơn vị khối lượng', 'ID đơn vị', 'Tấn đã ghi nhận', 'DWT', 'Cần đối chiếu', 'Hướng kiểm tra'],
    ...review.rows.map((row) => [row.operation_day, row.terminal_name, row.operation_code, row.id, row.voyage_id,
      row.cargo_name, row.quantity, row.quantity_unit, row.native_weight, row.unit_code, row.unit_id, row.tonnage, row.vessel_dwt,
      row.issues.map((issue) => REVIEW_ISSUES[issue]).join(' · '), row.review_note ?? '']),
  ];
}

export function dashboardCsv(data) {
  const { overview, meta } = data;
  const hasSignedInput = (meta.data_quality?.negative_value_count || 0) > 0;
  const status = { ready: 'Đủ dữ liệu tính', partial: 'Tạm tính, cần đối chiếu', unavailable: 'Chưa đủ dữ liệu tính', empty: 'Không phát sinh' };
  const shares = (items) => {
    const ratios = ratioAvailability(items.map((row) => row.tonnage), overview.total_tonnage, hasSignedInput, overview.tonnage_status);
    return [
      ['Tên', 'Tấn', ratios.available ? `${ratios.label} (%)` : 'Tỷ trọng (%)'],
      ...(ratios.available ? [] : [[ratios.reason]]),
      ...items.map((row) => [row.name, row.tonnage, ratios.available ? Math.round(row.tonnage / overview.total_tonnage * 1000) / 10 : null]),
    ];
  };
  const rows = [
    ['BÁO CÁO SẢN LƯỢNG — CẢNG NGHỆ TĨNH'],
    ['Từ ngày', meta.filters.start_date, 'Đến ngày', meta.filters.end_date, 'Phạm vi', TERMINALS[meta.filters.terminal]],
    ['Phạm vi sản lượng', productionScopeLabel(meta.filters.production_scope), 'Mã phạm vi', meta.filters.production_scope],
    ['Quy tắc phân loại chuyến', meta.berth_rule_version, 'Cầu ban đầu quyết định phạm vi của toàn chuyến'],
    ...(meta.unclassified_rows > 0 ? [['Phiếu chưa xác định cầu ngoài báo cáo', meta.unclassified_rows, 'Phiếu']] : []),
    ...(meta.source_read_at ? [['Đọc nguồn lúc (giờ Việt Nam)', formatTimestamp(meta.source_read_at)]] : []),
    ['Tổng hợp lúc (giờ Việt Nam)', formatTimestamp(meta.generated_at)],
    ['Kỳ so sánh', COMPARISONS[comparisonMode(meta.filters)], 'Từ ngày', meta.previous_period?.start_date, 'Đến ngày', meta.previous_period?.end_date],
    ...(meta.previous_period?.label ? [['Cách xác định kỳ so sánh', meta.previous_period.label]] : []),
    ['Chỉ tiêu', 'Giá trị', 'Đơn vị', 'Trạng thái'],
    ['Sản lượng thông qua', overview.total_tonnage, 'Tấn', status[overview.tonnage_status]],
    ['Container', overview.total_teu, 'TEU', status[overview.teu_status]],
    ['Chuyến tàu có phát sinh', overview.vessel_calls, 'Chuyến'],
    ...(meta.metric_coverage?.tonnage ? [['Chất lượng chỉ tiêu tấn', overview.tonnage_status], ['Bản ghi tấn có giá trị', meta.metric_coverage.tonnage.known_rows, 'Bản ghi đủ điều kiện đơn vị tấn', meta.metric_coverage.tonnage.eligible_rows], ['Bản ghi thiếu khối lượng', meta.metric_coverage.tonnage.missing_weight_rows, 'Bản ghi đơn vị khác', meta.metric_coverage.tonnage.excluded_native_rows]] : []),
    ...(isNumber(meta.metric_coverage?.tonnage?.empty_container_rows) ? [['Ô container trống tách riêng', meta.metric_coverage.tonnage.empty_container_rows]] : []),
    ...(meta.metric_coverage?.teu ? [['Chất lượng TEU', overview.teu_status], ['Bản ghi tính được TEU', meta.metric_coverage.teu.known_rows, 'Bản ghi container', meta.metric_coverage.teu.container_rows], ['Chưa tính được TEU', meta.metric_coverage.teu.missing_quantity_rows]] : []),
    ['Phạm vi TEU', TEU_NOTE],
    ...((meta.incomplete_period ?? isCurrentDayPeriod(meta.filters)) ? [['Lưu ý', 'Kỳ chưa chốt tại thời điểm đọc nguồn. Sản lượng và tỷ lệ so sánh đang tạm tính.']] : []),
    ...(data.daily_history ? [[], ['SẢN LƯỢNG THEO NGÀY'], ['Ngày', 'Tấn', 'TEU'], ...data.daily_history.map((row) => [row.date, row.tonnage, row.teu])] : []),
    [], ['SẢN LƯỢNG THEO THÁNG'], ['Tháng', 'Tấn', 'TEU'],
    ...data.history.map((row) => [row.date, row.tonnage, row.teu]),
    [], ['XÍ NGHIỆP'], ['Tên', 'Tấn', 'TEU'],
    ...data.terminals.map((row) => [row.name, row.tonnage, row.teu]),
    [], ['NHÓM HÀNG'], ...shares(data.cargo),
    [], ['HƯỚNG HÀNG'], ...shares(data.directions),
    [], ['KHÁCH HÀNG DẪN ĐẦU'], ['Tên', 'Xí nghiệp', 'Tấn'],
    ...data.customers.map((row) => [row.name, row.terminal_name, row.volume]),
    [], ['CHUYẾN TÀU TRONG KỲ'], ['Tàu', 'Mã chuyến', 'Xí nghiệp', 'Ngày làm hàng đầu kỳ', 'Ngày làm hàng cuối kỳ', 'Tấn', 'TEU', 'Số dòng tác nghiệp', 'Phạm vi sản lượng', 'ID cầu ban đầu', 'Mã cầu ban đầu', 'Thời điểm cầu ban đầu', 'Trạng thái xác định cầu'],
    ...data.voyages.map((row) => [row.vessel_name, row.voyage_code || row.voyage_id, row.terminal_name, row.first_operation_date, row.last_operation_date, row.tonnage, row.teu, row.record_count, productionScopeLabel(row.production_scope), row.initial_berth_id, row.initial_berth_code, row.initial_berth_at, row.berth_assignment_status]),
    [], ['NGUỒN DỮ LIỆU'], ['Xí nghiệp', 'Ngày ca mới nhất tại nguồn', 'Ngày ca mới nhất trong kỳ và phạm vi đã chọn', 'Số bản ghi trong kỳ'],
    ...(meta.sources || []).map((source) => [source.name, source.latest_operation_at?.slice(0, 10), source.latest_selected_operation_at?.slice(0, 10), source.record_count]),
    ...(data.native_units?.length ? [[], ['SẢN LƯỢNG CHƯA CỘNG VÀO TẤN'], ['Xí nghiệp', 'ID đơn vị', 'Mã đơn vị', 'Tên đơn vị', 'Giá trị theo đơn vị nguồn', 'Số bản ghi', 'Số bản ghi có giá trị'], ...data.native_units.map((row) => [row.terminal_name, row.unit_id, row.unit_code, row.unit_name, row.value, row.record_count, row.known_value_rows])] : []),
    ...reviewCsvRows(meta.review),
    [], ['ĐỊNH NGHĨA'], ...Object.entries(meta.definitions || {}),
    [], ['LƯU Ý DỮ LIỆU'], ...meta.warnings.map((warning) => [warning]),
    ...Object.values(meta.unavailable || {}).map((reason) => [reason]),
  ];
  return `\uFEFF${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}`;
}
