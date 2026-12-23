import { useState } from 'react';
import { formatTimestamp } from '../dashboard-data';
import { formatValue } from '../business-report';
import { readOnlyPreview } from '../preview/preview-mode';

const names = {reopen:'Mở lại năm', refresh:'Cập nhật hóa đơn', close:'Chốt năm'};
const impact = {
  reopen:'Cho phép nhân viên được phân quyền bổ sung quy cách và xác nhận mặt hàng. Mở lại chưa thay đổi số liệu.',
  refresh:'Đọc lại 12 tháng từ Bravo và lưu phiên bản mới. Đối chiếu lại các phân loại và điều chỉnh khi hóa đơn thay đổi.',
  close:'Đối chiếu với Bravo rồi khóa bổ sung mặt hàng. Nếu số liệu nguồn thay đổi, hệ thống sẽ yêu cầu cập nhật lại.',
};

export default function BusinessArchive({ snapshot, busy, onAction }) {
  const {year_state:state,report,archive_incomplete:incomplete}=snapshot;
  const [action,setAction]=useState('');
  const [reason,setReason]=useState('');
  const actions=state?.open ? ['refresh','close'] : state?.revision || incomplete ? ['reopen'] : ['reopen','close'];
  const label=state?.open ? 'Đang mở để rà soát' : state?.revision ? 'Đã chốt' : 'Chưa chốt';
  return <section className="biz-archive biz-block" aria-label="Bản lưu năm">
    <p className={incomplete?'biz-warning':'biz-advice'} role="status">
      Bản lưu năm {report.year} · {label}. Dữ liệu đến tháng {report.months.at(-1).month}, cập nhật lúc {report.asOf}.
      {incomplete && ' Chưa xác nhận đủ dữ liệu đến hết năm.'}
      {state?.open && snapshot.can_edit_specs ? ' Có thể bổ sung tại mục Mặt hàng.' : ' Chỉ xem và xuất báo cáo.'}
      {' '}Hóa đơn ghi bổ sung sau thời điểm lưu cần quản trị viên cập nhật.
    </p>
    {state?.can_manage && !readOnlyPreview && <div className="biz-row">
      <strong>Quản lý năm {report.year}</strong>
      <div className="biz-actions">{actions.map(id=><button type="button" key={id} disabled={busy}
        aria-pressed={action===id} onClick={()=>{setAction(id);setReason('');}}>{names[id]}</button>)}</div>
    </div>}
    {action && <form onSubmit={event=>{
      event.preventDefault();
      if (!busy && reason.trim()) onAction(action,reason.trim());
    }}>
      <p>{impact[action]}</p>
      <div className="biz-row">
        <label>Căn cứ {names[action].toLowerCase()} {report.year}
          <input value={reason} onChange={e=>setReason(e.target.value)} type="text" maxLength={300}
            required autoComplete="off" disabled={busy} placeholder="Ghi lý do hoặc văn bản liên quan"/>
        </label>
        <div className="biz-actions">
          <button type="button" disabled={busy} onClick={()=>setAction('')}>Hủy</button>
          <button type="submit" className="biz-accent" disabled={busy || !reason.trim()}>
            {busy?'Đang xử lý…':'Xác nhận '+names[action].toLowerCase()}
          </button>
        </div>
      </div>
    </form>}
    {state?.history?.length>0 && <details>
      <summary>Lịch sử quản lý năm · Tối đa 20 lần gần nhất</summary>
      {state.history.map(row=><p key={row.id}>
        <b>{formatTimestamp(row.at)} · {names[row.action]} · {row.by}</b><br/>
        {row.reason} · {formatValue(row.docs)} chứng từ · {formatValue(row.lines)} dòng
        {row.changed && ' · Đã thay đổi dữ liệu nguồn'}
      </p>)}
    </details>}
  </section>;
}
