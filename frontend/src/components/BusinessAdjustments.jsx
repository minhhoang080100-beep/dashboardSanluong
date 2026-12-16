import { useEffect, useId, useRef, useState } from 'react';
import { Check, ClipboardList, FilePlus2, Info, Send, X } from 'lucide-react';
import { canManageBusiness } from '../app-navigation';
import { formatTimestamp } from '../dashboard-data';
import './BusinessAdjustments.css';

const statuses = { pending: 'Chờ duyệt', approved: 'Đã duyệt', rejected: 'Đã từ chối', cancelled: 'Đã hủy' };
const actions = { create: 'Gửi đề nghị', approved: 'Duyệt', rejected: 'Từ chối', cancelled: 'Hủy đề nghị' };
const money = new Intl.NumberFormat('vi-VN', { signDisplay: 'exceptZero' });
const initial = { category: '', net: '0', vat: '0', reference: '', reason: '' };

function amount(value) {
  const raw = value.trim();
  if (!/^[+-]?(?:\d+|[1-9]\d{0,2}(?:\.\d{3})+)$/.test(raw)) return null;
  const number = Number(raw.replaceAll('.', ''));
  return Number.isSafeInteger(number) && Math.abs(number) <= 1e12 ? number : null;
}

function validationError(item) {
  if (!item.reference || !item.reason) return 'Vui lòng nhập chứng từ và lý do điều chỉnh.';
  if (item.net === null || item.vat === null) return 'Nhập số nguyên trong khoảng từ −1.000.000.000.000 đến 1.000.000.000.000 đồng.';
  if (!item.net && !item.vat) return 'Doanh thu hoặc VAT phải khác 0.';
  return '';
}

function decisions(item, user) {
  if (item.status !== 'pending' || item.created_by == null) return [];
  return String(item.created_by) === String(user.id) ? ['cancelled'] : ['approved', 'rejected'];
}

function Details({ item, report }) {
  return <>
    <h4>Tháng {item.month}/{report.year} · {item.category} · {report.labels[item.category]}</h4>
    <dl className="biz-adj-amounts">
      <div><dt>Doanh thu trước VAT</dt><dd>{money.format(item.net)} đ</dd></div>
      <div><dt>VAT</dt><dd>{money.format(item.vat)} đ</dd></div>
    </dl>
    <p className="biz-adj-text"><strong>Chứng từ</strong> {item.reference}</p>
    <p className="biz-adj-text"><strong>Lý do</strong> {item.reason}</p>
  </>;
}

function Confirmation({ request, report, onConfirm, onDismiss, busy, error }) {
  const dialog = useRef(null);
  const title = useId();
  const [note, setNote] = useState('');
  const { item, decision } = request;
  const required = decision === 'rejected';
  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);
  return <dialog className="biz-adj-dialog" ref={dialog} aria-labelledby={title}
    onCancel={(event) => { event.preventDefault(); if (!busy) onDismiss(); }}>
    <form onSubmit={(event) => { event.preventDefault(); onConfirm(note.trim()); }}>
      <h3 id={title}>Xác nhận {actions[decision].toLowerCase()}</h3>
      <Details item={item} report={report} />
      {decision === 'approved' && <p>Khoản này sẽ được tính vào báo cáo sau khi duyệt.</p>}
      {decision !== 'create' && <label>{required ? 'Lý do từ chối' : 'Ghi chú (không bắt buộc)'}
        <textarea value={note} rows={3} maxLength={1000} required={required} disabled={busy}
          onChange={(event) => setNote(event.target.value)} />
      </label>}
      {error && <p role="alert">{error}</p>}
      <div className="biz-adj-actions">
        <button className="button" type="button" onClick={onDismiss} disabled={busy}>Quay lại</button>
        <button className="button primary" type="submit" disabled={busy || (required && !note.trim())}>
          {busy ? 'Đang lưu…' : actions[decision]}
        </button>
      </div>
    </form>
  </dialog>;
}

export default function BusinessAdjustments(props) {
  // A draft belongs to one user and one source report, independent of the list filter.
  return <Adjustments key={JSON.stringify([props.user.id, props.report.report_id])} {...props} />;
}

function Adjustments({ user, report, adjustments, period, onSave, busy, readOnly }) {
  const [draft, setDraft] = useState(null);
  const [request, setRequest] = useState(null);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const writable = !readOnly && user.id != null && canManageBusiness(user);
  const locked = busy || saving;
  const fields = draft ?? { ...initial, month: period };
  const inPeriod = adjustments.filter((item) => item.report_id === report.report_id && (!period || item.month === Number(period)));
  const items = inPeriod.filter((item) => !status || item.status === status);
  const pending = inPeriod.filter((item) => item.status === 'pending').length;
  const entry = (name) => ({
    value: fields[name],
    onChange: (event) => {
      setDraft({ ...fields, [name]: event.target.value });
      setError('');
      setSuccess('');
    },
  });

  function prepare(item, decision) {
    if (locked || !writable || savingRef.current) return;
    setSuccess('');
    setError('');
    if (decision === 'create') {
      const invalid = validationError(item);
      if (invalid) { setError(invalid); return; }
    }
    setRequest({ item, decision });
  }

  async function confirm(note) {
    if (!request || !writable || locked || savingRef.current) return;
    const { item, decision } = request;
    const creating = decision === 'create';
    if (!creating) {
      const current = inPeriod.find((row) => row.id === item.id);
      if (!current || !decisions(current, user).includes(decision)) {
        setError('Đề nghị đã thay đổi. Hãy quay lại và kiểm tra danh sách.');
        return;
      }
      if (decision === 'rejected' && !note) return;
    }
    savingRef.current = true;
    setSaving(true);
    setError('');
    try {
      if (creating) {
        await onSave(item);
        setDraft(null);
        setStatus('');
      } else await onSave({ decision, note }, item.id);
      setSuccess(creating ? `Đã gửi đề nghị tháng ${item.month}/${report.year} để duyệt.` : `${statuses[decision]} đề nghị tháng ${item.month}/${report.year}.`);
      setRequest(null);
    } catch (failure) {
      setError(failure.message || 'Chưa xác nhận được kết quả. Hãy kiểm tra danh sách trước khi thử lại.');
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  return <section className="biz-adj-root" aria-label="Điều chỉnh doanh thu">
    <p className="biz-adj-intro"><Info size={17} aria-hidden="true" />
      Chỉ các khoản đã duyệt được tính vào báo cáo. Dữ liệu gốc trên Bravo giữ nguyên.
    </p>
    {success && <p className="biz-adj-success" role="status">{success}</p>}
    <div className="biz-adj-layout">
      {writable && <form className="biz-adj-form" aria-label="Tạo đề nghị điều chỉnh" onSubmit={(event) => {
        event.preventDefault();
        prepare({ month: Number(fields.month), category: fields.category, net: amount(fields.net),
          vat: amount(fields.vat), reason: fields.reason.trim(), reference: fields.reference.trim() }, 'create');
      }}>
        <h3><FilePlus2 size={18} aria-hidden="true" />Đề nghị điều chỉnh</h3>
        <fieldset disabled={locked}>
          <label>Tháng điều chỉnh
            <select required {...entry('month')}>
              <option value="">Chọn tháng</option>
              {report.months.map(({ month }) => <option key={month} value={month}>Tháng {month}/{report.year}</option>)}
            </select>
          </label>
          {period && fields.month && fields.month !== period && <small>Tháng điều chỉnh khác tháng đang xem.</small>}
          <label>Khoản mục
            <select required {...entry('category')}>
              <option value="">Chọn khoản mục</option>
              {Object.entries(report.labels).map(([code, name]) => <option key={code} value={code}>{code} · {name}</option>)}
            </select>
          </label>
          <label>Doanh thu trước VAT (đồng)<input type="text" required {...entry('net')} /></label>
          <label>VAT (đồng)<input type="text" required {...entry('vat')} /></label>
          <small>Dùng số âm để giảm, số dương để tăng. Nhập 0 cho khoản giữ nguyên.</small>
          <label>Chứng từ tham chiếu<input required maxLength={255} {...entry('reference')} /></label>
          <label>Lý do điều chỉnh<textarea required rows={3} maxLength={1000} {...entry('reason')} /></label>
          {error && !request && <p role="alert">{error}</p>}
          <button type="submit" className="button primary"><Send size={16} aria-hidden="true" />Gửi đề nghị</button>
        </fieldset>
      </form>}
      <div className="biz-adj-list">
        <div className="biz-adj-top">
          <h3><ClipboardList size={18} aria-hidden="true" />Danh sách đề nghị</h3>
          <select aria-label="Trạng thái đề nghị" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">Tất cả trạng thái</option>
            {Object.entries(statuses).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
          </select>
        </div>
        <p className="biz-adj-count">{items.length} / {inPeriod.length} đề nghị · {pending} chờ duyệt trong kỳ</p>
        {!items.length && <p className="biz-adj-empty">{busy ? 'Đang tải đề nghị…' : status ? 'Không có đề nghị ở trạng thái này.' : 'Chưa có đề nghị trong kỳ.'}</p>}
        {items.map((item) => <article className="biz-adj-row" key={item.id}>
          <div className="biz-adj-top">
            <span className="biz-adj-status" data-status={item.status}>{statuses[item.status] ?? item.status}</span>
            <span>{item.created_by_name || item.created_by} · {formatTimestamp(item.created_at)}</span>
          </div>
          <Details item={item} report={report} />
          {item.reviewed_at && <p className="biz-adj-count">{statuses[item.status]} · {item.reviewed_by_name || item.reviewed_by} · {formatTimestamp(item.reviewed_at)}</p>}
          {item.note && <p className="biz-adj-text"><strong>Ghi chú</strong> {item.note}</p>}
          {writable && item.status === 'pending' && <div className="biz-adj-actions">
            {String(item.created_by) === String(user.id) && <small>Cần quản trị viên khác duyệt.</small>}
            {decisions(item, user).map((decision) => <button type="button" key={decision} disabled={locked}
              className={decision === 'approved' ? 'button primary' : 'button'} onClick={() => prepare(item, decision)}>
              {decision === 'approved' ? <Check size={16} aria-hidden="true" /> : <X size={16} aria-hidden="true" />}
              {actions[decision]}
            </button>)}
          </div>}
        </article>)}
      </div>
    </div>
    {writable && request && <Confirmation request={request} report={report} onConfirm={confirm}
      onDismiss={() => { setRequest(null); setError(''); }} busy={locked} error={error} />}
  </section>;
}
