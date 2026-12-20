import { comparisonMode, presetDates, todayInVietnam, validateFilters, withComparison } from './dashboard-data.js';
import { isReportProductionScope } from './production-scope.js';
import { relativePeriodType } from './report-period.js';

export function allowedTerminals(user) {
  const scopes = ['cua_lo', 'ben_thuy'].filter((value) => Array.isArray(user?.terminals) && user.terminals.includes(value));
  return scopes.length === 2 ? ['all', ...scopes] : scopes;
}

export function restoreFilterPreference(user, today = todayInVietnam()) {
  const scopes = allowedTerminals(user);
  const defaults = { filters: { ...presetDates('month', today), terminal: scopes[0] || 'cua_lo', production_scope: 'nghe_tinh' }, preset: 'month' };
  try {
    const saved = JSON.parse(localStorage.getItem(`port-report-filters-${user.id}`));
    if (!saved || !scopes.includes(saved.terminal) || validateFilters(saved, today)) return defaults;
    const { preset, ...fields } = saved;
    const filters = withComparison(fields, comparisonMode(fields));
    if (!isReportProductionScope(filters.production_scope)) filters.production_scope = 'nghe_tinh';
    // Legacy preferences and inconsistent shortcut metadata must keep their exact dates.
    if (!relativePeriodType(preset) || presetDates(preset, filters.end_date)?.start_date !== filters.start_date) {
      return { filters, preset: null };
    }
    return { filters: { ...filters, ...presetDates(preset, today) }, preset };
  } catch { return defaults; }
}

export function restoreFilters(user) {
  return restoreFilterPreference(user).filters;
}

export function rememberFilters(user, filters, preset = null) {
  const saved = relativePeriodType(preset) ? { ...filters, preset } : filters;
  try { localStorage.setItem(`port-report-filters-${user.id}`, JSON.stringify(saved)); } catch { /* Optional browser preference. */ }
}
