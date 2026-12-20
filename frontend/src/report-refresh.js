import { presetDates, todayInVietnam } from './dashboard-data.js';
import { relativePeriodType } from './report-period.js';

export const AUTO_REFRESH_MS = 120000;
export function reportRequestRefresh(request, filterKey, handledRevision) {
  // A refresh action belongs to one selection and is consumed when it starts.
  // Returning to that selection later must use its cached report normally.
  return request.revision !== handledRevision && request.filterKey === filterKey && request.forceRefresh === true;
}
export function currentReportPeriod(filters, today = todayInVietnam()) {
  return Boolean(filters?.start_date && filters.start_date <= today && filters.end_date === today);
}
function canRefresh({ visible, reportView, loading, hasDraft, modalOpen, editing }) {
  return visible && reportView && !loading && !hasDraft && !modalOpen && !editing;
}
export function shouldAutoRefresh(options) {
  return Boolean(options.enabled && currentReportPeriod(options.filters, options.today) && canRefresh(options));
}
export function rolloverFilters({ filters, preset, today, ...context }) {
  if (!relativePeriodType(preset) || !filters?.end_date || filters.end_date >= today || !canRefresh(context)) return null;
  return { ...filters, ...presetDates(preset, today) };
}
export function restoreAutoRefresh(user) {
  try { return localStorage.getItem(`port-report-auto-refresh-${user.id}`) === 'true'; } catch { return false; }
}
export function rememberAutoRefresh(user, enabled) {
  try { localStorage.setItem(`port-report-auto-refresh-${user.id}`, String(enabled)); } catch { /* Optional preference. */ }
}
