import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, FilePenLine, Search } from 'lucide-react';
import { apiRequest } from '../api-client';
import { formatTimestamp } from '../dashboard-data';
import { formatValue as fmt, sites } from '../business-report';
import './BusinessSpecs.css';

const day = (line) => line.date.split('-').reverse().join('/');
const number = (line) => line.number ? 'HĐ ' + line.number : 'Chưa có số HĐ';
function reference(line) {
  const document = line.document_number && line.document_serial
    ? 'CT ' + line.document_serial + ' / ' + line.document_number
    : 'Mã dòng ' + line.key.slice(0, 8).toUpperCase();
  return line.ordinal ? document + ' · Dòng ' + line.ordinal : document;
}
const label = (line) => line.option ? line.history[0].label : line.changed ? 'Nguồn đã thay đổi' : 'Chờ xác nhận';

function Specification({lines, options, onDismiss, onSave, busy}) {
  const dialog = useRef(null);
  const [error,setError] = useState('');
  const first = lines[0];
  const single = lines.length === 1;
  const [option,setOption] = useState(single ? first.option : '');
  const [note,setNote] = useState(single && first.option ? first.history[0].note : '');
  const choice = options.find((o) => o.code === option);
  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    return () => el.close();
  }, []);
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setError('');
    try {
      await onSave({selection:lines.map(({key,version})=>({key,version})),option,note:note.trim()});
    } catch (e) {
      setError(e.message);
    }
  }
  return <dialog ref={dialog} className="biz-adj-dialog spec-dialog" aria-labelledby="spec-title"
    onCancel={(e)=>{e.preventDefault(); if (!busy) onDismiss();}}>
    <form onSubmit={submit}>
      <h3 id="spec-title">{first.option ? 'Sửa quy cách' : 'Bổ sung quy cách'} · {first.source}</h3>
      <p>{lines.length} dòng · {fmt(lines.reduce((sum,l)=>sum+l.net,0))} đồng trước VAT</p>
      <div className="spec-summary">{lines.map((item)=><p key={item.key}>
        <strong>{number(item)}</strong> · {reference(item)}<br/>
        {day(item)} · {sites[item.unit]} ·{' '}
        {item.service} · {fmt(item.quantity)} {item.uom} · {fmt(item.net)} đ
      </p>)}</div>
      <label>Quy cách hoặc loại hàng
        <select required value={option} disabled={busy} onChange={(e)=>setOption(e.target.value)}>
          <option value="">Chọn theo chứng từ</option>
          {options.map((o)=><option key={o.code} value={o.code}>{o.label}</option>)}
          <option value="note">Chỉ ghi chú, chờ xác nhận</option>
          {single && first.option && <option value="reset">Hủy bổ sung, đưa về chờ xác nhận</option>}
        </select>
      </label>
      <p className="biz-advice">{choice ? 'Doanh thu được xếp vào '+choice.group+' → '+choice.type+'.' :
        option ? 'Các dòng đã chọn sẽ ở nhóm Chờ xác nhận.' : 'Nếu chưa có loại phù hợp, chọn “Chỉ ghi chú” để tiếp tục chờ xác nhận.'}</p>
      <label>{option==='note' ? 'Thông tin cần bổ sung' : 'Ghi chú hoặc căn cứ (nếu có)'}
        <input type="text" required={option==='note'} value={note} maxLength={300} autoComplete="off"
          placeholder="Ví dụ, quy cách ghi trên phiếu giao hàng" disabled={busy} onChange={(e)=>setNote(e.target.value)}/>
      </label>
      <p className="biz-note">Áp dụng cho các dòng đã chọn ở cả hai chế độ báo cáo nếu hóa đơn đã phát hành. Giữ nguyên chứng từ Bravo.</p>
      {error && <p className="biz-error" role="alert">{error}</p>}
      <div className="biz-row">
        <button type="button" disabled={busy} onClick={onDismiss}>Quay lại</button>
        <button type="submit" disabled={busy || !option || (option==='note' && !note.trim())} className="biz-accent">
          <Check size={16}/>{busy ? 'Đang lưu…' : 'Lưu quy cách'}</button>
      </div>
    </form>
  </dialog>;
}

function History({line}) {
  return !line.history.length ? <span>{label(line)}</span> : <details>
    <summary>{label(line)} · Lịch sử</summary>
    {line.history.map((entry,index)=><p key={index}>
      <b>{entry.label}</b>{entry.previous_source && ' (dữ liệu cũ)'}{entry.note && ' · '+entry.note}
      <small>{entry.by} · {formatTimestamp(entry.at)}</small>
    </p>)}
    <small>Tối đa 5 lần gần nhất</small>
  </details>;
}

export default function BusinessSpecs({ctx, ready, busy, onClose, onSave, onForbidden}) {
  const [filters, setFilters] = useState({source:'',state:'pending',number:''});
  const [result, setResult] = useState(null);
  const [editing, setEditing] = useState(null);
  const [picked, setPicked] = useState([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const active = useRef(null);
  const list = useRef(null);
  const disabled = busy || loading;
  const sources = [...new Set(ctx.goodsPaths.items.filter((item)=>item.group==='Chờ xác nhận'
    || ctx.months.some((m)=>Object.hasOwn(m[ctx.mode].goods_splits || {},item.source))).map((item)=>item.source))];
  const scope = {report_id:ctx.report.report_id,month:Number(ctx.period),mode:ctx.mode};
  useEffect(()=>()=>active.current?.abort(),[]);
  function update(field) {
    return {value:filters[field],disabled,onChange:(e)=>{
      setFilters({...filters,[field]:e.target.value});
      setResult(null);
      setPicked([]);
      setError('');
      setMessage('');
    }};
  }
  async function search(page) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setLoading(true);
    setError('');
    setPicked([]);
    try {
      const body={...scope,...filters,number:filters.number.trim(),page,spec_revision:ctx.specRevision};
      const data=await apiRequest('/business/goods/specs/search',{method:'POST',body,signal:controller.signal});
      if (controller.signal.aborted) return;
      if (!Array.isArray(data?.lines) || data.spec_revision!==ctx.specRevision) throw new Error('Tải lại báo cáo để kiểm tra dữ liệu.');
      setResult(data);
      requestAnimationFrame(()=>list.current?.scrollIntoView({block:'nearest'}));
    } catch (e) {
      if (controller.signal.aborted) return;
      setResult(null);
      if (e.status===401 || e.status===403) onForbidden(e.message);
      else setError(e.message);
    } finally {
      active.current=null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  async function save(values) {
    const leavesPage = (filters.state==='noted' && values.option!=='note')
      || (filters.state==='pending' && !['reset','note'].includes(values.option))
      || (filters.state==='done' && ['reset','note'].includes(values.option));
    const page = leavesPage && editing.length===result.lines.length && result.pages===result.page
      ? Math.max(1,result.page-1) : result.page;
    const view = {...filters,number:filters.number.trim(),page};
    const data = await onSave({...scope,...values,view});
    setEditing(null);
    setPicked([]);
    const refreshed = data.result?.spec_revision===data.spec_revision;
    setMessage('Đã lưu '+data.saved+' dòng '+editing[0].source+'. '+(refreshed
      ? (['reset','note'].includes(values.option) ? 'Các dòng này đang chờ xác nhận.' : 'Bảng mặt hàng và Excel đã cập nhật.')
      : 'Tải lại báo cáo để xem thay đổi mới nhất.'));
    setResult(refreshed ? data.result : null);
    requestAnimationFrame(()=>list.current?.scrollIntoView({block:'nearest'}));
  }
  return <section className="biz-block biz-specs" aria-labelledby="spec-heading">
    <div className="biz-row"><h2 id="spec-heading">Bổ sung quy cách · {ctx.name}</h2>
      <button type="button" onClick={onClose} className="biz-link"><ArrowLeft size={16}/>Về bảng mặt hàng</button>
    </div>
    {!ready ? <p className="biz-warning">Cần bản cập nhật mới từ Bravo để xác minh từng dòng hóa đơn. Tải lại báo cáo khi kết nối sẵn sàng.</p> : <>
      <p className="biz-note">Chỉ chọn cùng lúc các dòng cùng tên và cùng quy cách. CT là ký hiệu và số chứng từ đã đối chiếu trên Bravo. Thứ tự dòng tính trước khi lọc. Khi thiếu thông tin chứng từ, dùng mã dòng để phân biệt.</p>
      <form className="biz-row spec-filters" onSubmit={(e)=>{e.preventDefault();setMessage('');search(1);}}>
        <label>Tên trên Bravo<select {...update('source')}><option value="">Tất cả mặt hàng</option>
          {sources.map((name)=><option key={name} value={name}>{name}</option>)}</select></label>
        <label>Tình trạng<select {...update('state')}>
          <option value="pending">Chờ xác nhận</option><option value="noted">Chờ xác nhận có ghi chú</option>
          <option value="done">Đã phân nhóm</option><option value="all">Tất cả</option>
        </select></label>
        <label>Số hóa đơn<input type="text" autoComplete="off" placeholder="Không bắt buộc" maxLength={50} {...update('number')}/></label>
        <button className="biz-accent" type="submit" disabled={disabled}><Search size={16}/>{loading?'Đang tra cứu…':'Xem dòng hóa đơn'}</button>
      </form>
      {message && <p className="spec-success" role="status">{message}</p>}
      {error && <p className="biz-error" role="alert">{error}</p>}
      {result && <>
        <div className="biz-row spec-toolbar" ref={list}>
          <strong>{result.total ? fmt(result.total)+' dòng hóa đơn' : 'Không có dòng phù hợp'}</strong>
          {!!picked.length && <div className="biz-actions">
            <button type="button" disabled={disabled} onClick={()=>setPicked([])}>Bỏ chọn</button>
            <button type="button" className="biz-accent" disabled={disabled} onClick={()=>setEditing(picked)}>
              <FilePenLine size={16}/>Bổ sung {picked.length} dòng</button>
          </div>}
        </div>
        {result.lines.map((line)=>{
          const selected=picked.includes(line);
          return <article className={'spec-item'+(selected?' is-picked':'')} key={line.key}>
            <label><input type="checkbox" aria-label={'Chọn '+line.source+' · '+number(line)+' · '+reference(line)}
              checked={selected} disabled={disabled || !!line.option || (picked.length>0 && picked[0].source!==line.source)}
              onChange={()=>setPicked(selected ? picked.filter((i)=>i!==line) : [...picked,line])}/>
              <span><b>{line.source}</b><small>{number(line)}</small><small className="spec-ref">{reference(line)}</small></span>
            </label>
            <div>{day(line)} · {sites[line.unit]}<small>{line.service || 'Chưa rõ dịch vụ'} · {fmt(line.quantity)} {line.uom}</small></div>
            <div className="spec-money">{fmt(line.net)} đ<small>Trước VAT</small></div>
            <div className={'spec-state'+(line.option && line.option!=='note'?' is-done':'')}><History line={line}/></div>
            <div className="biz-row"><button type="button" disabled={disabled || !!picked.length} onClick={()=>setEditing([line])}>
              <FilePenLine size={15}/>{line.option?'Sửa':'Bổ sung'}</button></div>
          </article>;
        })}
        {result.pages>1 && <div className="biz-page">
          <button type="button" disabled={disabled || result.page<=1} onClick={()=>search(result.page-1)}><ArrowLeft size={15}/>Trước</button>
          {result.page} / {result.pages}
          <button type="button" disabled={disabled || result.page>=result.pages} onClick={()=>search(result.page+1)}>Sau<ArrowRight size={15}/></button>
        </div>}
      </>}
      {editing && <Specification lines={editing} options={result.options[editing[0].source]}
        busy={busy} onDismiss={()=>setEditing(null)} onSave={save}/>}
    </>}
  </section>;
}
