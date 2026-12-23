// Never show a higher alert band or 100% by rounding a shortfall up.
const percent = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2, roundingMode: 'trunc' });
const truncates = percent.resolvedOptions().roundingMode === 'trunc';

export function formatPlanRate(value) {
  if (!Number.isFinite(value)) return '—';
  const shown = truncates ? value : Math.trunc(value * 100) / 100;
  return percent.format(shown) + '%';
}

export function planRate(actual, target) {
  // Correct binary noise around exact hundredths (e.g. 0.565 / 2.825).
  const raw = actual / target * 100;
  const nearest = Math.round(raw * 100) / 100;
  if (actual < target && nearest >= 100) return raw;
  return Math.abs(raw - nearest) <= Number.EPSILON * Math.max(1, Math.abs(raw)) * 2 ? nearest : raw;
}

export function capturedPlanRate(row) {
  if (!Number.isFinite(row.completion_percent)) return null;
  // Older snapshots persisted a rounded percentage. Use only the two
  // corresponding captured values, never a later target or actual.
  return Number.isFinite(row.actual) && Number.isFinite(row.target) && row.target > 0
    ? planRate(row.actual, row.target) : row.completion_percent;
}
