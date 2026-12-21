import { CalendarPlus, Plus, Trash2 } from 'lucide-react';
import { parseVietnamesePlanAmount, planAmountInput } from '../management-data.js';
import { milestoneBounds, milestonePreset } from '../plan-milestones.js';
import './PlanMilestones.css';

function formattedAmount(value) {
  try { return planAmountInput(parseVietnamesePlanAmount(value)); }
  catch { return ''; }
}

export default function PlanMilestones({ form, setForm, disabled, error }) {
  const rows = form.milestones || [];
  const bounds = milestoneBounds(form);
  const eligible = form.metric === 'tonnage' && form.period_type !== 'voyage';
  const target = formattedAmount(form.amount);
  const preset = milestonePreset(form, target);
  const finalIndex = bounds?.end_date ? rows.findIndex((row) => row.date === bounds.end_date) : -1;
  const showTarget = eligible && target && finalIndex >= 0 && formattedAmount(rows[finalIndex].amount) !== target;
  const hasInterim = rows.some((row) => row.date && row.date >= bounds?.start_date && row.date < bounds?.end_date);
  const outOfOrder = eligible && rows.every((row) => row.date) && rows.some((row, i) => i > 0 && row.date < rows[i - 1].date);
  const update = (next) => setForm({ ...form, milestones: next });
  return <fieldset className="plan-milestones management-wide" disabled={disabled}>
    <legend>Mốc tiến độ lũy kế (tùy chọn)</legend>
    {eligible && <p>Nhập số tấn cần đạt từ đầu kỳ đến từng mốc để duyệt cùng kế hoạch.
      {!hasInterim && ['month', 'quarter', 'year'].includes(form.period_type) && bounds?.start_date < bounds?.end_date &&
        <strong> Thêm mốc trước ngày kết thúc để đánh giá tiến độ trong kỳ.</strong>}
      {preset && form.period_type === 'month' && ' Mẫu tháng gồm ngày 5, 10, 15, 20, 25 và ngày cuối tháng.'}
      {preset && rows.length > 0 && ' Các mốc đã nhập được giữ nguyên.'}
      {preset && target && finalIndex < 0 && ' Mẫu điền sẵn chỉ tiêu cả kỳ cho mốc cuối.'}
    </p>}
    {!eligible && <p>Chỉ dùng cho kế hoạch tấn theo kỳ.{rows.length > 0 && ' Hãy xóa các mốc trước khi đổi sang loại kế hoạch này.'}</p>}
    {rows.map((row, index) => <div className="plan-milestone-row" key={index}>
      <label>Ngày mốc {index + 1}<input type="date" min={bounds?.start_date || '2000-01-01'} max={bounds?.end_date || '2099-12-31'} value={row.date} onChange={(event) => update(rows.map((item, i) => i === index ? { ...item, date: event.target.value } : item))} required /></label>
      <label>Tấn lũy kế mốc {index + 1}<input type="text" inputMode="decimal" placeholder="Ví dụ 50.000" value={row.amount} aria-invalid={Boolean(error && !String(row.amount ?? '').trim())} onChange={(event) => update(rows.map((item, i) => i === index ? { ...item, amount: event.target.value } : item))} required /></label>
      <button className="button" type="button" aria-label={`Xóa mốc ${index + 1}`} onClick={() => update(rows.filter((_, i) => i !== index))}><Trash2 size={15} aria-hidden="true" />Xóa mốc</button>
    </div>)}
    {error && <p className="plan-field-error" role="alert">{error}</p>}
    {showTarget && <p role="status">Mốc cuối kỳ khác chỉ tiêu cả kỳ. Cảnh báo cuối kỳ sẽ căn cứ vào chỉ tiêu {target} tấn.</p>}
    <div className="management-actions">
      <button type="button" className="button" disabled={!eligible || rows.length >= 366} onClick={() => update([...rows, { date: '', amount: '' }])}><Plus size={15} aria-hidden="true" />Thêm mốc tiến độ</button>
      {preset && <button type="button" className="button" onClick={() => update(preset)}>
        <CalendarPlus size={15} aria-hidden="true" />
        {form.period_type === 'month' ? 'Thêm mốc theo mẫu' : 'Thêm mốc cuối từng tháng'}
      </button>}
      {showTarget && <button type="button" className="button" onClick={() => update(rows.map((row, i) => i === finalIndex ? { ...row, amount: target } : row))}>Dùng chỉ tiêu cả kỳ</button>}
      {outOfOrder && <button type="button" className="button" onClick={() => update([...rows].sort((a, b) => a.date.localeCompare(b.date)))}>Sắp xếp mốc theo ngày</button>}
    </div>
  </fieldset>;
}
