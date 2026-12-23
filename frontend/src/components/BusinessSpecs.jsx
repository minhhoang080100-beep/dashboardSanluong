import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, FilePenLine, Search } from 'lucide-react';
import { apiRequest } from '../api-client';
import { formatTimestamp } from '../dashboard-data';
import { formatValue as fmt, sites } from '../business-report';
import './BusinessSpecs.css';

const day = (line) => line.date.split('-').reverse().join('/');
const number = (line) => line.number ? 'HĐ ' + line.number : 'Chưa có số HĐ';
const lineRef = (line) => line.key.slice(0,12).toUpperCase();
const noteOnly = (line) => ['vat_only','zero'].includes(line.review_group);
const confirmed = (line) => !!line.option && line.option!=='note';
const reviewGroups = {
  all:'Tất cả lý do',
  suggested:'Có gợi ý mặt hàng',
  unmatched:'Thiếu căn cứ xác định hàng',
  ambiguous:'Có nhiều khả năng hoặc ngoại lệ',
  adjustment:'Hóa đơn điều chỉnh',
  values:'Kiểm tra số lượng hoặc tiền',
  vat_only:'Chỉ phát sinh VAT',
  zero:'Số lượng, tiền và VAT đều bằng 0',
  other:'Kiểm tra mã hoặc trạng thái',
};
function viewParams(filters,page,missing) {
  const base={source:filters.source,state:filters.state,number:filters.number.trim(),page};
  if (!missing) return base;
  if (base.number && !/^[A-Za-z0-9._/-]+$/.test(base.number)) {
    throw new Error('Kiểm tra số hóa đơn. Chỉ dùng chữ không dấu, chữ số hoặc các dấu . _ / -');
  }
  const codes=filters.services.trim() ? filters.services.split(',').map(s=>s.trim()) : [];
  if (codes.length>20 || codes.some(s=>!/^[1-9][0-9]{0,9}$/.test(s) || Number(s)>2147483647)) {
    throw new Error('Nhập tối đa 20 mã dịch vụ bằng số nguyên dương, cách nhau bằng dấu phẩy.');
  }
  const ref=filters.line_ref.trim().toUpperCase();
  if (ref && !/^[A-F0-9]{12}$/.test(ref)) throw new Error('Nhập đủ 12 ký tự của mã dòng, chỉ gồm chữ A đến F và chữ số.');
  return {...base,source:'',queue:'missing',review_group:filters.review_group,
    ...(codes.length ? {service_ids:[...new Set(codes.map(Number))]} : {}),
    ...(ref ? {line_ref:ref} : {})};
}
function matchesPage(data,revision,missing) {
  if (!Array.isArray(data?.lines) || data.spec_revision!==revision) return false;
  return !missing || data.lines.every(line=>line.source==='' && line.fingerprint && line.key
    && Array.isArray(line.history) && Array.isArray(data.options?.['']));
}
function reference(line) {
  const document = line.document_number && line.document_serial
    ? 'CT ' + line.document_serial + ' / ' + line.document_number
    : 'Mã dòng ' + lineRef(line);
  return line.ordinal ? document + ' · Dòng ' + line.ordinal : document;
}
const label = (line) => line.option && line.history.length ? line.history[0].label : line.changed ? 'Nguồn đã thay đổi' : 'Chờ xác nhận';

function useSpecDialog() {
  const dialog = useRef(null);
  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    return () => el.close();
  }, []);
  return dialog;
}

function Specification({lines, options, onDismiss, onSave, busy}) {
  const dialog = useSpecDialog();
  const [error,setError] = useState('');
  const first = lines[0];
  const single = lines.length === 1;
  const [option,setOption] = useState(single ? first.option : '');
  const [note,setNote] = useState(single && first.option ? first.history[0].note : '');
  const choice = options.find((o) => o.code === option);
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

function DocumentRef({line}) {
  return <>
    <b>Mã dòng {lineRef(line)}</b>
    <small className="spec-ref">{line.document_number
      ? 'CT '+(line.document_serial ? line.document_serial+' / ' : '')+line.document_number
      : 'Chưa có số CT'}{line.ordinal ? ' · Dòng '+line.ordinal : ''}</small>
    <small>{number(line)} · {day(line)} · {sites[line.unit]}</small>
  </>;
}

function Service({line}) {
  return <>{line.service_id!=null && 'DV '+line.service_id+' · '}{line.service || 'Chưa rõ dịch vụ'}
    <small>{fmt(line.quantity)} {line.uom}</small></>;
}

function Suggestion({line,options}) {
  if (noteOnly(line)) return <p className="spec-hint">Chỉ được ghi chú cho dòng này.</p>;
  if (!line.suggestion) return null;
  const match=options.find(o=>o.code===line.suggestion.code);
  return <p className="spec-hint"><strong>Gợi ý · {line.suggestion.label}
    {match && ' ('+match.group+' → '+match.type+')'}</strong> {line.suggestion.reason}</p>;
}

function Confirmation({line,options,onDismiss,onSave,busy}) {
  const dialog=useSpecDialog();
  const [error,setError]=useState('');
  const [action,setAction]=useState(noteOnly(line)?'note':'assign');
  const [group,setGroup]=useState('');
  const [option,setOption]=useState('');
  const [note,setNote]=useState('');
  const groups=[...new Set(options.map(o=>o.group))];
  const types=options.filter(o=>o.group===group);
  const choice=types.find(o=>o.code===option);
  const allowed=note.trim() && (action!=='assign' || choice) && (!noteOnly(line) || action==='note');
  async function submit(event) {
    event.preventDefault();
    if (busy || !allowed) return;
    setError('');
    try {
      const {key,version,fingerprint}=line;
      await onSave({selection:[{key,version,fingerprint}],option:action==='assign'?option:action,note:note.trim()});
    } catch(e) {
      setError(e.message);
    }
  }
  return <dialog ref={dialog} className="biz-adj-dialog spec-dialog spec-confirm-dialog" aria-labelledby="spec-title"
    onCancel={e=>{e.preventDefault(); if (!busy) onDismiss();}}>
    <form onSubmit={submit}>
      <h3 id="spec-title">{noteOnly(line)?'Ghi chú dòng hóa đơn':confirmed(line)?'Sửa xác nhận mặt hàng':'Xác nhận mặt hàng'}</h3>
      <div className="spec-summary">
        <p><DocumentRef line={line}/><Service line={line}/>
          <small>Trước VAT {fmt(line.net)} đ · VAT {fmt(line.vat)} đ</small></p>
      </div>
      {line.option && <p className="biz-note">Hiện tại · {label(line)}{line.history[0]?.note && ' · '+line.history[0].note}</p>}
      <Suggestion line={line} options={options}/>
      {!noteOnly(line) && <label>Thao tác
        <select aria-label="Thao tác" value={action} disabled={busy} onChange={e=>{setAction(e.target.value);setNote('');setError('');}}>
          <option value="assign">{confirmed(line)?'Sửa xác nhận theo chứng từ':'Xác nhận theo chứng từ'}</option>
          {!confirmed(line) && <option value="note">Chỉ ghi chú, chưa xác nhận</option>}
          {line.option && <option value="reset">{confirmed(line)?'Hủy xác nhận':'Hủy ghi chú'}</option>}
        </select>
      </label>}
      {action==='assign' && <div className="spec-choices">
        <label>Nhóm hàng
          <select aria-label="Nhóm hàng" required value={group} disabled={busy} onChange={e=>{setGroup(e.target.value);setOption('');}}>
            <option value="">Chọn nhóm hàng</option>
            {groups.map(name=><option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        <label>Loại hàng
          <select aria-label="Loại hàng" required value={option} disabled={busy || !group} onChange={e=>setOption(e.target.value)}>
            <option value="">Chọn loại hàng</option>
            {types.map(o=><option key={o.code} value={o.code}>{o.type===o.label?o.type:o.type+' · '+o.label}</option>)}
          </select>
        </label>
      </div>}
      <label>{action==='assign'?'Căn cứ xác nhận':action==='reset'?'Lý do hủy':'Ghi chú'}
        <input type="text" required maxLength={300} autoComplete="off" value={note} disabled={busy}
          placeholder={action==='assign'?'Ví dụ, số hợp đồng hoặc bảng kê':action==='reset'?'Vì sao cần đưa dòng này về chờ xác nhận?':'Ghi thông tin cần kiểm tra thêm'}
          onChange={e=>setNote(e.target.value)}/>
      </label>
      <p className="biz-advice">{action==='assign'
        ? 'Chỉ xác nhận sau khi kiểm tra chứng từ. Việc phân nhóm trên báo cáo giữ nguyên hóa đơn Bravo.'
        : action==='reset'?'Dòng này sẽ trở về trạng thái chờ xác nhận. Lịch sử vẫn được giữ lại.'
        :'Dòng này vẫn nằm trong nhóm chưa xác định mặt hàng.'}</p>
      {error && <p className="biz-error" role="alert">{error}</p>}
      <div className="biz-row">
        <button type="button" disabled={busy} onClick={onDismiss}>Quay lại</button>
        <button type="submit" disabled={busy || !allowed} className="biz-accent"><Check size={16} aria-hidden="true"/>
          {busy?'Đang lưu…':action==='assign'?'Lưu xác nhận':action==='note'?'Lưu ghi chú':confirmed(line)?'Hủy xác nhận':'Hủy ghi chú'}
        </button>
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

export default function BusinessSpecs({ctx, archiveRevision, ready, busy, onClose, onSave, onForbidden, queue='spec'}) {
  const missing=queue==='missing';
  const [filters, setFilters] = useState({
    source:'',number:'',review_group:'all',services:'',line_ref:'',
    state:missing && ctx.missingLines===0 && ctx.goodsPaths.missingSupplementedLines>0 ? 'done':'pending',
  });
  const [result, setResult] = useState(null);
  const [editing, setEditing] = useState(null);
  const [picked, setPicked] = useState([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const active = useRef(null);
  const list = useRef(null);
  const feedback = useRef(null);
  const disabled = busy || loading;
  const sources = [...new Set(ctx.goodsPaths.items.filter((item)=>item.source && (item.group==='Chờ xác nhận'
    || ctx.months.some((m)=>Object.hasOwn(m[ctx.mode].goods_splits || {},item.source)))).map((item)=>item.source))];
  const scope = {report_id:ctx.report.report_id,month:Number(ctx.period),mode:ctx.mode,
    ...(ctx.historical ? {year:ctx.report.year,archive_revision:archiveRevision} : {})};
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
      const body={...scope,...viewParams(filters,page,missing),spec_revision:ctx.specRevision};
      const data=await apiRequest('/business/goods/specs/search',{method:'POST',body,signal:controller.signal});
      if (controller.signal.aborted) return;
      if (!matchesPage(data,ctx.specRevision,missing)) {
        throw new Error('Tải lại báo cáo để kiểm tra dữ liệu.');
      }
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
    const view = viewParams(filters,page,missing);
    const data = await onSave({...scope,...values,view});
    setEditing(null);
    setPicked([]);
    const refreshed = matchesPage(data.result,data.spec_revision,missing);
    const saved=missing ? 'Đã lưu 1 dòng · '+lineRef(editing[0]) : 'Đã lưu '+data.saved+' dòng '+editing[0].source;
    setMessage(saved+'. '+(refreshed
      ? (['reset','note'].includes(values.option) ? 'Đang chờ xác nhận.' : 'Bảng mặt hàng và Excel đã cập nhật.')
      : 'Tải lại báo cáo để xem thay đổi mới nhất.'));
    setResult(refreshed ? data.result : null);
    requestAnimationFrame(()=>feedback.current?.scrollIntoView({block:'nearest'}));
  }
  return <section className="biz-block biz-specs" aria-labelledby="spec-heading">
    <div className="biz-row"><h2 id="spec-heading">{missing?'Xác nhận mặt hàng':'Bổ sung quy cách'} · {ctx.name}</h2>
      <button type="button" onClick={onClose} className="biz-link"><ArrowLeft size={16}/>Về bảng mặt hàng</button>
    </div>
    {!ready ? <p className="biz-warning">Cần bản cập nhật mới từ Bravo để xác minh từng dòng hóa đơn. Tải lại báo cáo khi kết nối sẵn sàng.</p> : <>
      {missing ? <p className="biz-note">Tra bằng mã dòng 12 ký tự từ tệp rà soát. Gợi ý dựa trên chứng từ trong kỳ đang chọn. Chọn cả năm để có thêm căn cứ đối chiếu. Chọn “Đã xác nhận” để xem, sửa hoặc hủy.</p>
        : <p className="biz-note">Chỉ chọn cùng lúc các dòng cùng tên và cùng quy cách. CT là ký hiệu và số chứng từ đã đối chiếu trên Bravo. Thứ tự dòng tính trước khi lọc. Khi thiếu thông tin chứng từ, dùng mã dòng để phân biệt.</p>}
      <form className={'biz-row spec-filters'+(missing?' spec-missing-filters':'')} onSubmit={(e)=>{e.preventDefault();setMessage('');search(1);}}>
        {!missing && <label>Tên trên Bravo<select {...update('source')}><option value="">Tất cả mặt hàng</option>
          {sources.map((name)=><option key={name} value={name}>{name}</option>)}</select></label>}
        <label>Tình trạng<select aria-label="Tình trạng" {...update('state')}>
          <option value="pending">Chờ xác nhận</option><option value="noted">Chờ xác nhận có ghi chú</option>
          <option value="done">{missing?'Đã xác nhận':'Đã phân nhóm'}</option><option value="all">Tất cả</option>
        </select></label>
        {missing && <>
          <label>Lý do cần kiểm tra<select aria-label="Lý do cần kiểm tra" {...update('review_group')}>
            {Object.entries(reviewGroups).map(([id,name])=><option key={id} value={id}>{name}</option>)}
          </select></label>
          <label>Mã dịch vụ<input type="text" autoComplete="off" placeholder="Ví dụ 871,1938" maxLength={240} {...update('services')}/></label>
          <label>Mã dòng<input type="text" autoComplete="off" spellCheck={false} placeholder="12 ký tự" {...update('line_ref')}/></label>
        </>}
        <label>Số hóa đơn<input type="text" autoComplete="off" placeholder="Không bắt buộc" maxLength={50} {...update('number')}/></label>
        <button className="biz-accent" type="submit" disabled={disabled}><Search size={16}/>{loading?'Đang tra cứu…':'Xem dòng hóa đơn'}</button>
      </form>
      {message && <p ref={feedback} className="spec-success" role="status">{message}</p>}
      {error && <p className="biz-error" role="alert">{error}</p>}
      {result && <>
        <div className="biz-row spec-toolbar" ref={list}>
          <div className="spec-totals" role="status">
            <strong>{result.total ? fmt(result.total)+' dòng hóa đơn'+(missing?' trên tất cả các trang':'') : 'Không có dòng phù hợp'}</strong>
            {missing && result.total>0 && <><span>Trước VAT {fmt(result.net)} đ</span><span>VAT {fmt(result.vat)} đ</span></>}
          </div>
          {!!picked.length && <div className="biz-actions">
            <button type="button" disabled={disabled} onClick={()=>setPicked([])}>Bỏ chọn</button>
            <button type="button" className="biz-accent" disabled={disabled} onClick={()=>setEditing(picked)}>
              <FilePenLine size={16}/>Bổ sung {picked.length} dòng</button>
          </div>}
        </div>
        {result.lines.map((line)=>{
          if (missing) return <article className="spec-item spec-missing-line" key={line.key}>
            <div><DocumentRef line={line}/></div>
            <div><Service line={line}/><small>{reviewGroups[line.review_group]}</small></div>
            <div className="spec-money">{fmt(line.net)} đ<small>Trước VAT</small><small>VAT {fmt(line.vat)} đ</small></div>
            <div className={'spec-state'+(confirmed(line)?' is-done':'')}><History line={line}/></div>
            <div className="biz-row"><button type="button" disabled={disabled} onClick={()=>setEditing([line])}>
              <FilePenLine size={15} aria-hidden="true"/>{noteOnly(line)?'Ghi chú':line.option?'Sửa':'Xác nhận'}</button></div>
            <Suggestion line={line} options={result.options['']}/>
          </article>;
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
      {editing && (missing ? <Confirmation line={editing[0]} options={result.options[''] || []}
        busy={busy} onDismiss={()=>setEditing(null)} onSave={save}/> : <Specification lines={editing} options={result.options[editing[0].source]}
        busy={busy} onDismiss={()=>setEditing(null)} onSave={save}/>)}
    </>}
  </section>;
}
