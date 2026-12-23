import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Bell, Check, ChevronRight, RefreshCw, Settings2, X } from 'lucide-react';
import { TERMINALS, formatDate, formatNumber, formatTimestamp, todayInVietnam } from '../dashboard-data';
import { formatPlanRate as rate } from '../plan-rate.js';
import './PlanAlerts.css';

const STATUS = { open: 'Chờ tiếp nhận', acknowledged: 'Đã tiếp nhận', planned: 'Đã có phương án', resolved: 'Đã đóng' };
const KINDS = { data: 'Kiểm tra dữ liệu', test: 'Kế hoạch thử', waiting: 'Chờ đánh giá', normal: 'Đạt mốc' };
const RECIPIENTS = ['', 'Đơn vị', 'Phòng Kinh doanh', 'Ban lãnh đạo'];
const active = (item) => ['open', 'acknowledged', 'planned'].includes(item.status) && ['production', 'data'].includes(item.kind);
const FILTERS = {
  'Đang mở': active, 'Chưa đọc': (item) => item.unread, 'Tất cả': () => true, 'Đã đóng': (item) => item.status === 'resolved',
};
const tons = (value) => Number.isFinite(value) ? formatNumber(value) + ' tấn' : '—';
const refOf = ({ id, version }) => ({ id, version });
const errorText = (error) => error?.message || (typeof error === 'string' && error) || 'Chưa thể cập nhật cảnh báo. Vui lòng thử lại.';

function subject({ terminal, period_key: key, period_type: type }) {
  const [year, part] = key.split('-');
  const period = type === 'month' ? 'Tháng ' + part + '/' + year
    : type === 'quarter' ? 'Quý ' + part?.slice(-1) + '/' + year
    : type === 'year' ? 'Năm ' + year : key;
  return TERMINALS[terminal]?.replace('Xí nghiệp ', '') + ' · ' + period;
}

function Badge({ item }) {
  const tone = item.kind === 'production' ? 'level-' + item.level : item.kind;
  return <span className={'pa-tag pa-' + tone}>{KINDS[item.kind] || 'Cấp ' + item.level}</span>;
}

function summary(item) {
  if (item.kind !== 'production' || item.percent == null || item.gap == null) return item.reason;
  return 'Đạt ' + rate(item.percent) + ' mốc ' + formatDate(item.milestone_date) + ' · Thiếu ' + tons(item.gap);
}

export function AlertBell({ data, onOpen, error }) {
  const count = data?.unread ?? 0;
  const failed = error || data?.failed;
  const label = 'Cảnh báo kế hoạch' + (failed ? ' · Lỗi cập nhật' : count ? ' · ' + count + ' chưa đọc' : '');
  return <button type="button" className="plan-alert-bell" aria-label={label} title={label} aria-haspopup="dialog" onClick={() => onOpen()}>
    <Bell aria-hidden="true" size={20} />
    {(failed || count > 0) && <span aria-hidden="true">{failed ? '!' : count > 99 ? '99+' : count}</span>}
  </button>;
}

function AlertRow({ item, onOpen }) {
  return <button type="button" className="pa-row" data-alert-id={item.id} onClick={() => onOpen(item.id)}>
    <Badge item={item} />
    <span className="pa-row-body">
      <strong>{subject(item)}{item.unread && <span className="pa-unread">Chưa đọc</span>}</strong>
      <span>{summary(item)}</span>
    </span>
    <span className="pa-state">{STATUS[item.status]}{item.escalation > item.level && item.kind === 'production' && active(item)
      && <span>Đã báo {RECIPIENTS[item.escalation]}</span>}</span>
    <ChevronRight size={16} aria-hidden="true" />
  </button>;
}

export function AlertOverview({ data, error, onOpen }) {
  const items = data?.items.filter(active) ?? [];
  if (!items.length && !error && !data?.failed) return null;
  return <section className="plan-alert-overview" aria-label="Cảnh báo kế hoạch">
    <button type="button" className="pa-heading" onClick={() => onOpen()} aria-haspopup="dialog">
      <Bell size={17} aria-hidden="true" />
      <strong>Cảnh báo kế hoạch{items.length > 0 && ' · ' + items.length + ' đang mở'}</strong>
      <span>Xem tất cả</span><ChevronRight size={16} aria-hidden="true" />
    </button>
    <p className="pa-muted pa-scope">Theo dõi các kỳ kế hoạch trong phạm vi được cấp, độc lập với bộ lọc báo cáo.</p>
    {(error || data?.failed) && <p role="alert" className="pa-error">Chưa cập nhật được cảnh báo. Mở danh sách để thử lại.</p>}
    {items.slice(0, 3).map((item) => <AlertRow key={item.id} item={item} onOpen={onOpen} />)}
  </section>;
}

function Details({ item }) {
  const production = item.kind === 'production';
  const recipient = item.terminal === 'all' && item.escalation === 1 ? 'Phòng Kinh doanh' : RECIPIENTS[item.escalation];
  const namedInReason = recipient && item.escalation_reason?.toLowerCase().includes(recipient.toLowerCase());
  return <div className="pa-detail">
    <div className="pa-flex"><Badge item={item} /><h3>{subject(item)}</h3><span className="pa-state">{STATUS[item.status]}</span></div>
    <p>{item.reason}</p>
    {item.kind === 'data' && <p className="pa-muted">Chưa đánh giá mức độ chậm tiến độ.{item.missing_days > 0 && ' Cần kiểm tra ' + item.missing_days + ' ngày dữ liệu.'}</p>}
    {item.production_paused && <p className="pa-muted">Đang giữ phản hồi của mốc sản lượng trước khi gián đoạn. Phương án kiểm tra dữ liệu được theo dõi riêng.</p>}
    {item.kind !== 'data' && item.milestone_date && <>
      <h4>Mốc lũy kế ngày {formatDate(item.milestone_date)}</h4>
      <dl className="pa-metrics">
        <div><dt>Chỉ tiêu</dt><dd>{tons(item.expected)}</dd></div>
        <div><dt>Thực hiện</dt><dd>{tons(item.actual)}</dd></div>
        <div><dt>Còn thiếu</dt><dd>{tons(item.gap)}</dd></div>
        <div><dt>Đạt</dt><dd>{rate(item.percent)}</dd></div>
      </dl>
    </>}
    {item.kind !== 'data' && item.cumulative != null && <>
      <h4>Tiến độ cả kỳ đến {formatDate(item.as_of)}{item.days_left > 0 && ' · Còn ' + item.days_left + ' ngày'}</h4>
      <dl className="pa-metrics">
        <div><dt>Kế hoạch</dt><dd>{tons(item.target)}</dd></div>
        <div><dt>Lũy kế</dt><dd>{tons(item.cumulative)}</dd></div>
        <div><dt>Còn lại</dt><dd>{tons(item.remaining)}</dd></div>
        <div><dt>{item.days_left > 0 ? 'Cần mỗi ngày' : 'Thời gian'}</dt><dd>{item.days_left === 0 ? 'Đã hết kỳ' : tons(item.daily_required)}</dd></div>
      </dl>
    </>}
    {production && item.failures > 1 && <p>Chưa đạt {item.failures} mốc liên tiếp.</p>}
    {active(item) && <div className="pa-notice">
      {recipient && !namedInReason && <p>Thông báo đến <strong>{recipient}</strong>.</p>}
      {item.escalation_reason && <p>{item.escalation_reason}</p>}
      {item.remedy_due && <p>Hạn khắc phục <strong>{formatDate(item.remedy_due)}</strong></p>}
      {item.response_due && item.status !== 'planned' && <p>{item.escalation >= 2 ? 'Hạn lập phương án' : 'Hạn phản hồi'} <strong>{formatTimestamp(item.response_due)}</strong></p>}
    </div>}
  </div>;
}

function History({ history = [] }) {
  if (!history.length) return null;
  return <section className="pa-history" aria-label="Lịch sử xử lý">
    <h3>Lịch sử xử lý</h3>
    <ol>{history.map((entry, index) => <li key={index}>
      <span className="pa-muted"><time dateTime={entry.at}>{formatTimestamp(entry.at)}</time> · {entry.by || 'Hệ thống'}</span>
      <p>{entry.message}</p>
      {entry.actual != null && entry.expected != null && <p className="pa-muted">Thực hiện {tons(entry.actual)} trên {tons(entry.expected)}</p>}
      {entry.cause && <p><strong>Nguyên nhân</strong> · {entry.cause}</p>}
      {entry.remedy && <p><strong>Phương án</strong> · {entry.remedy}</p>}
      {entry.expected_tons != null && <p>Dự kiến bù {tons(entry.expected_tons)}</p>}
      {entry.due_date && <p>Hạn khắc phục {formatDate(entry.due_date)}</p>}
    </li>)}</ol>
  </section>;
}

function ResponseForm({ item, disabled, run }) {
  const previous = item.status === 'planned' && (item.current_plan
    ?? item.history?.find((entry) => entry.action === 'plan' && (!entry.kind || entry.kind === item.kind)));
  const [draftVersion, setDraftVersion] = useState(null);
  const stale = draftVersion != null && draftVersion !== item.version;
  const today = todayInVietnam();
  async function save(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = new FormData(form);
    const expected = input.get('expected_tons');
    const values = { cause: input.get('cause').trim(), remedy: input.get('remedy').trim(),
      expected_tons: expected ? Number(expected) : null, due_date: input.get('due_date') };
    for (const name of ['cause', 'remedy']) {
      if (!values[name]) {
        const field = form.elements.namedItem(name);
        field.setCustomValidity('Vui lòng điền nội dung.');
        field.reportValidity();
        return;
      }
    }
    if (await run('plan', { ...refOf(item), ...values }, 'Đã lưu phương án khắc phục.')) setDraftVersion(null);
  }
  return <form className="pa-form" onSubmit={save} onChange={(event) => {
    event.target.setCustomValidity('');
    setDraftVersion((version) => version ?? item.version);
  }}>
    <div className="pa-flex">
      <h3>{previous ? 'Cập nhật phương án' : 'Phản hồi của đơn vị'}</h3>
      {item.status === 'open' && <button type="button" disabled={disabled || stale} className="pa-btn pa-ack" onClick={async () => {
        if (await run('acknowledge', refOf(item), 'Đã tiếp nhận cảnh báo.')) setDraftVersion(null);
      }}><Check size={16} aria-hidden="true" />Tiếp nhận</button>}
    </div>
    <label>Nguyên nhân<textarea required name="cause" maxLength="500" rows="2" defaultValue={previous?.cause} /></label>
    <label>Phương án khắc phục<textarea required name="remedy" maxLength="1000" rows="3" defaultValue={previous?.remedy} /></label>
    <div className="pa-fields">
      {item.kind === 'production' && <label>Sản lượng dự kiến bù (tấn)
        <input name="expected_tons" type="number" min="0" max="1000000000000" step="0.001" placeholder="Không bắt buộc" defaultValue={previous?.expected_tons} />
      </label>}
      <label>Hạn khắc phục<input required name="due_date" type="date" min={today} defaultValue={previous?.due_date >= today ? previous.due_date : ''} /></label>
    </div>
    {stale && <div role="alert" className="pa-error">Cảnh báo vừa thay đổi. Xem lại số liệu và lịch sử trước khi lưu.
      <button type="button" className="pa-btn" onClick={() => setDraftVersion(item.version)}>Đã xem thay đổi</button>
    </div>}
    <button type="submit" className="pa-btn pa-primary" disabled={disabled || stale}>Lưu phương án</button>
  </form>;
}

function Thresholds({ warning, critical }) {
  if (!(Number(critical) > 0 && Number(critical) < Number(warning) && Number(warning) < 100)) return null;
  return <div className="pa-legend">
    <p><span className="pa-tag pa-level-1">Cấp 1</span> Từ {warning}% đến dưới 100%</p>
    <p><span className="pa-tag pa-level-2">Cấp 2</span> Từ {critical}% đến dưới {warning}%</p>
    <p><span className="pa-tag pa-level-3">Cấp 3</span> Dưới {critical}%</p>
    <p className="pa-muted">Cuối kỳ, nếu chưa đạt chỉ tiêu, mức thấp nhất là cấp 2. Khi quá hạn phản hồi, hệ thống có thể báo lên cấp quản lý cao hơn mà vẫn giữ nguyên mức chậm tiến độ.</p>
  </div>;
}

function AlertSettings({ settings, disabled, run }) {
  const [draft, setDraft] = useState(null);
  const edited = draft || settings;
  const stale = edited.revision !== settings.revision;
  async function save(event) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const payload = { warning: Number(values.get('warning')), critical: Number(values.get('critical')),
      response_hours: Number(values.get('response_hours')), revision: edited.revision };
    if (payload.critical >= payload.warning) {
      const field = event.currentTarget.elements.namedItem('critical');
      field.setCustomValidity('Mốc cấp 2 và 3 phải nhỏ hơn mốc cấp 1 và 2.');
      field.reportValidity();
      return;
    }
    if (await run('settings', payload, 'Đã lưu thiết lập cảnh báo.')) setDraft(null);
  }
  function update(event) {
    event.target.form.elements.namedItem('critical').setCustomValidity('');
    setDraft({ ...edited, [event.target.name]: event.target.value });
  }
  return <form className="pa-form" onSubmit={save}>
    <h3>Thiết lập cảnh báo toàn công ty</h3>
    <p>Tính theo tỷ lệ sản lượng thực hiện so với chỉ tiêu tại mốc lũy kế đã duyệt.</p>
    <div className="pa-fields">
      <label>Mốc phân biệt cấp 1 và 2 (%)<input type="number" name="warning" min="2" max="99" required value={edited.warning} readOnly={disabled} onChange={update} /></label>
      <label>Mốc phân biệt cấp 2 và 3 (%)<input type="number" name="critical" min="1" max="98" required value={edited.critical} readOnly={disabled} onChange={update} /></label>
      <label>Hạn phản hồi (giờ)<input type="number" name="response_hours" min="1" max="168" required value={edited.response_hours} readOnly={disabled} onChange={update} /></label>
    </div>
    <Thresholds {...edited} />
    {stale && <div role="alert" className="pa-error">Người khác đã thay đổi thiết lập. Vui lòng kiểm tra lại trước khi nhập.
      <button type="button" className="pa-btn" onClick={() => setDraft(null)}>Dùng thiết lập mới</button>
    </div>}
    <button type="submit" className="pa-btn pa-primary" disabled={disabled || stale}>Lưu thiết lập</button>
  </form>;
}

function AlertList({ data, onOpen, filter, setFilter }) {
  const current = filter || (data.items.some(active) ? 'Đang mở' : 'Tất cả');
  const rows = data.items.filter(FILTERS[current]);
  const noChecks = !data.checked_at && !data.items.length;
  return <>
    <div className="pa-tabs" role="group" aria-label="Lọc cảnh báo">
      {Object.keys(FILTERS).map((label) => <button type="button" key={label} aria-pressed={current === label} onClick={() => setFilter(label)}>
        {label}{label === 'Chưa đọc' && data.unread > 0 && ' (' + data.unread + ')'}
      </button>)}
    </div>
    {rows.map((item) => <AlertRow item={item} key={item.id} onOpen={onOpen} />)}
    {!rows.length && <p className="pa-empty">
      {noChecks ? data.checking ? 'Đang kiểm tra tiến độ…' : 'Chưa có kết quả kiểm tra tiến độ.'
        : current === 'Tất cả' ? 'Chưa có kế hoạch trong phạm vi theo dõi.' : 'Không có cảnh báo phù hợp với bộ lọc.'}
    </p>}
    {data.settings && <details className="pa-guide">
      <summary>Cách tính ba cấp cảnh báo</summary>
      <p>So sánh sản lượng thông qua với chỉ tiêu tại mốc lũy kế đã duyệt. Cảnh báo dữ liệu được theo dõi riêng.</p>
      <Thresholds {...data.settings} />
    </details>}
  </>;
}

export function AlertCenter({ data, error, busy, initialId, onClose, onReload, onAction }) {
  const dialog = useRef(null);
  const content = useRef(null);
  const readKey = useRef(null);
  const [page, setPage] = useState(initialId ?? null);
  const [filter, setFilter] = useState(null);
  const [feedback, setFeedback] = useState(null);
  const item = data?.items.find((row) => row.id === page);
  const disabled = busy || data?.checking;

  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);

  useEffect(() => {
    if (!item?.unread || busy) return;
    const key = item.id + '/' + item.version;
    if (readKey.current === key) return;
    readKey.current = key;
    onAction('read', refOf(item)).catch((err) => {
      if (readKey.current === key) setFeedback({ error: errorText(err) });
    });
  }, [busy, item, onAction]);

  function navigate(next) {
    setFeedback(null);
    setPage(next);
    readKey.current = null;
    content.current.scrollTop = 0;
    dialog.current.querySelector('.pa-close').focus();
  }
  async function run(action, payload, success) {
    setFeedback(null);
    try {
      await onAction(action, payload);
      setFeedback({ success });
      return true;
    } catch (err) {
      setFeedback({ error: errorText(err) });
      return false;
    }
  }
  function reload() {
    setFeedback(null);
    readKey.current = null;
    onReload();
  }

  return <dialog ref={dialog} className="plan-alert-center" aria-labelledby="pa-title"
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="pa-header">
      <div>
        <h2 id="pa-title">Cảnh báo kế hoạch</h2>
        <p className="pa-muted">{data?.checking ? 'Đang kiểm tra tiến độ…' : data?.checked_at
          ? 'Kiểm tra lúc ' + formatTimestamp(data.checked_at) : 'Sản lượng thông qua · Cảng Nghệ Tĩnh'}</p>
      </div>
      <button type="button" className="pa-btn pa-reload" title="Tải lại cảnh báo" aria-label="Tải lại cảnh báo" onClick={reload} disabled={busy}>
        <RefreshCw size={17} aria-hidden="true" />
      </button>
      <button type="button" className="pa-btn pa-close" title="Đóng" aria-label="Đóng cảnh báo" onClick={onClose}><X size={20} aria-hidden="true" /></button>
    </div>
    {(feedback?.error || error) ? <p className="pa-error" role="alert">{feedback?.error || errorText(error)}</p>
      : feedback?.success && <p className="pa-success" role="status">{feedback.success}</p>}
    <div className="pa-content" ref={content} aria-busy={Boolean(busy)}>
      {data?.failed && <p className="pa-error" role="alert">Lần kiểm tra gần nhất gặp lỗi. {data.checked_at
        ? 'Đang hiển thị kết quả lưu lúc ' + formatTimestamp(data.checked_at) + '.' : 'Chưa có kết quả đã lưu.'}</p>}
      {page != null && <button type="button" className="pa-btn pa-back" onClick={() => navigate(null)}>
        <ArrowLeft size={16} aria-hidden="true" />Danh sách
      </button>}
      {!data ? !error && <p className="pa-empty" role="status">Đang tải cảnh báo…</p>
        : page === 'settings' && data.can_configure
          ? <AlertSettings settings={data.settings} run={run} disabled={disabled} />
          : page == null ? <>
            {data.can_configure && <div className="pa-tools">
              <button type="button" className="pa-btn pa-settings" onClick={() => navigate('settings')}>
                <Settings2 size={16} aria-hidden="true" />Thiết lập
              </button>
              <button type="button" className="pa-btn pa-check" disabled={disabled} onClick={() => run('check', {}, 'Đã gửi yêu cầu kiểm tra tiến độ.')}>
                <RefreshCw size={16} aria-hidden="true" />{data.checking ? 'Đang kiểm tra…' : 'Kiểm tra ngay'}
              </button>
            </div>}
            <AlertList data={data} filter={filter} setFilter={setFilter} onOpen={navigate} />
          </> : item ? <>
            <Details item={item} />
            {active(item) && item.can_respond && <ResponseForm
              key={[item.id, item.kind, item.kind === 'data' ? item.reason : item.level].join('/')}
              item={item} disabled={disabled} run={run} />}
            <History history={item.history} />
          </> : <p className="pa-empty">Cảnh báo này không còn trong danh sách.</p>}
    </div>
  </dialog>;
}
