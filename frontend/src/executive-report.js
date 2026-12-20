import { permittedHash } from './app-navigation.js';
import { invoiceCounts, selectReport } from './business-report.js';

// Bravo aggregates cannot be prorated to match a particular shift, terminal or berth.
export function businessPeriod(user, filters, today) {
  if (permittedHash('#business', user) !== '#business') return null;
  const { start_date: start, end_date: end, terminal, production_scope: scope } = filters;
  if (terminal !== 'all' || scope !== 'nghe_tinh') {
    return { reason: 'Bravo chỉ có doanh thu toàn công ty, gồm Cầu 5.' };
  }
  const year = Number(start.slice(0, 4));
  const first = Number(start.slice(5, 7));
  const last = Number(end.slice(5, 7));
  const monthEnd = new Date(Date.UTC(year, last, 0)).toISOString().slice(0, 10);
  const yearToDate = first === 1 && (end === today || end.endsWith('-12-31'));
  const quarter = Math.ceil(first / 3);
  const quarterly = first === quarter * 3 - 2 && (last === quarter * 3 || (end === today && last < quarter * 3));
  if (start > end || end > today || !start.endsWith('-01') || start.slice(0, 4) !== end.slice(0, 4)
      || (end !== monthEnd && end !== today) || (first !== last && !yearToDate && !quarterly)) {
    return { reason: 'Bravo tổng hợp theo tháng. Chọn trọn tháng, quý, năm hoặc từ đầu kỳ đến hôm nay.' };
  }
  const month = first === last ? first : yearToDate ? null : 'Q' + quarter;
  return { year, month, first, last, end, mode: 'posted', tab: 'revenue' };
}

export function businessSummary(snapshot, period) {
  if (!period || period.reason || snapshot?.report?.year !== period.year) return null;
  const { report, adjustments } = snapshot;
  const months = [...(report.months || []), ...(report.provisional || [])];
  if (!Array.isArray(adjustments) || !months.every(m => Number.isSafeInteger(m?.posted?.net)
      && m.posted.audit?.goods && m.posted.byCode)) return null;
  const ctx = selectReport(snapshot, period.month ? String(period.month) : '', 'posted');
  if (!ctx || !Number.isSafeInteger(ctx.net)) return null;
  // Never let a missing month fall back to the full report, or include extra months in the year.
  const first = period.first ?? (period.month || 1);
  if (ctx.months.length !== period.last - first + 1 || ctx.months.some((m, i) => m.month !== first + i)) return null;
  // The API formats times in Vietnam as HH:MM ngày DD/MM/YYYY.
  const stamp = ctx.asOf?.match(/(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!stamp || [stamp[3], stamp[2], stamp[1]].join('-') < period.end) return null;
  return {
    net: ctx.net, asOf: ctx.asOf, missing: ctx.missing, missingLines: ctx.missingLines,
    reviewLines: ctx.goodsPaths?.reviewLines, review: ctx.goodsPaths?.review,
    missingNumbers: ctx.months.every(m => m.issued?.invoiceStatuses) ? invoiceCounts(ctx).missing : null,
    taxMismatch: ctx.revenueNotes.taxMismatch, historical: snapshot.historical,
    stale: ['failed', 'busy', 'year'].includes(snapshot.refresh_status),
    trend: (ctx.quarter ? ctx.months : ctx.periods).map(({ month, posted }) => ({
      month, net: posted.net, partial: Number(stamp[3]) === period.year && Number(stamp[2]) === month,
    })),
  };
}
