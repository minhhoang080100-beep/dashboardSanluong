import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowLeft, ArrowRight, BriefcaseBusiness, ChartNoAxesCombined, CircleAlert, FilePenLine, FileSpreadsheet, Package, Printer, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api-client';
import { readOnlyPreview } from '../preview/preview-mode';
import { businessCsv, businessTable, formatValue as fmt, monthLabel, monthTons, selectReport, signed, workbookPath } from '../business-report';
import BusinessAdjustments from './BusinessAdjustments';
import './Business.css';

const tabs = [
  ['revenue', 'Doanh thu', ChartNoAxesCombined],
  ['volume', 'Sản lượng', Package],
  ['adjustments', 'Điều chỉnh', FilePenLine],
];
const views = {
  revenue: [['items','Theo khoản mục'], ['goods','Theo mặt hàng'], ['units','Theo đơn vị'],
    ['months','Theo tháng'], ['statuses','Theo trạng thái']],
  volume: [['invoiceTons','Theo hóa đơn Bravo'], ['unitTons','Theo xí nghiệp'], ['monthlyTons','Theo tháng']],
};
const modeNames = { posted:'Đã hạch toán', issued:'Chỉ đã phát hành' };
const pageSize = 30;
const color = (n) => n > 0 ? 'biz-up' : n < 0 ? 'biz-down' : '';

function Metrics({items}) {
  return <div className="biz-metrics" aria-live="polite">{items.map(([name, number, detail, cls]) =>
    <div className="biz-metric" key={name}>
      <span>{name}</span><strong className={cls}>{number}</strong><small>{detail}</small>
    </div>)}</div>;
}

function cards(ctx, tab) {
  const {net, vat, docs, lines, plus, taxPlus, tons, unknownQty, repeatTons, changes} = ctx;
  if (tab === 'volume') return [
    ['Tấn dịch vụ', fmt(tons), 'Theo số lượng ghi trên hóa đơn'],
    ['Số chứng từ', fmt(docs), fmt(lines)+' dòng dịch vụ'],
    ['Có thể tính lặp', fmt(repeatTons), 'Chứng từ lặp tấn qua dịch vụ'],
    ['Thiếu số lượng', fmt(unknownQty), 'Dòng đơn vị tấn chưa ghi lượng'],
  ];
  const original = ['Bravo trước VAT',fmt(net),fmt(docs)+' chứng từ · '+fmt(lines)+' dòng'];
  if (changes.length) return [
    original,
    ['Điều chỉnh trước VAT',signed(plus),fmt(changes.length)+' khoản đã duyệt · VAT '+signed(taxPlus),color(plus)],
    ['Sau duyệt trước VAT',fmt(net+plus),'Đã cộng điều chỉnh'],
    ['Tổng sau VAT',fmt(net+vat+plus+taxPlus),'Bao gồm '+fmt(vat+taxPlus)+' đồng VAT'],
  ];
  return [
    original,
    ['Thuế VAT',fmt(vat),'Đồng'],
    ['Tổng sau VAT',fmt(net+vat),'Đồng'],
    ['Số chứng từ',fmt(docs),fmt(lines)+' dòng hóa đơn'],
  ];
}

function Trend({ctx, tab, onSelect}) {
  const {periods, mode, period} = ctx;
  const volume = tab === 'volume';
  const data = periods.map((m) => ({
    month: String(m.month), value: volume ? monthTons(m[mode]) : m[mode].net,
  }));
  const valid = data.filter((d) => d.value != null);
  const peak = Math.max(1,...valid.map((d) => Math.abs(d.value)));
  const chosen = period ? data.find((d) => d.month === period) : valid.reduce((a,b) => !a || b.value > a.value ? b : a, null);
  return <section className="biz-block biz-trend">
    <div className="biz-row">
      <h2>{volume ? 'Tấn dịch vụ trên hóa đơn' : 'Doanh thu Bravo trước VAT'}</h2>
      {chosen && <span>{period ? '' : 'Cao nhất · '}{monthLabel(chosen.month)} &nbsp;
        <b>{fmt(chosen.value)} {volume?'tấn':'đ'}</b>
      </span>}
    </div>
    <div className="biz-bars" role="group" aria-label="Lọc theo tháng">
      {data.map(({month,value}) => {
        const title = monthLabel(month) + ' · ' + (value == null ? 'Chưa có số lượng' : fmt(value) + (volume?' tấn':' đồng'));
        return <button key={month} type="button" title={title} aria-label={title} aria-pressed={period===month}
          onClick={()=>onSelect(period===month?'':month)}>
          <span>{value == null ? '—' : <i className={value<0?'negative':''} style={{height:Math.abs(value)*100/peak+'%',minHeight:value?2:0}} />}</span>
          <b>{month.padStart(2,'0')}</b>
        </button>;
      })}
    </div>
    <small>Chọn cột để xem một tháng, chọn lại để xem cả kỳ.</small>
  </section>;
}

function Table({model, title, noteFirst}) {
  const [page, setPage] = useState(0);
  const {rows, headers, total, note, signs} = model;
  const pages = Math.ceil(rows.length / pageSize);
  const index = Math.min(page,Math.max(0,pages-1));
  const row = (cells,key) => <tr key={key}>{cells.map((x,i) => i===0
    ? <th scope="row" key={i}>{x}</th>
    : <td key={i} data-label={headers[i]} className={typeof x === 'string' ? 'biz-text' : signs.includes(i) ? color(x) : ''}>
      {signs.includes(i) ? signed(x) : fmt(x)}
    </td>)}</tr>;
  return <>
    {noteFirst && <p className="biz-note">{note}</p>}
    {rows.length ? <div className="biz-scroll" role="region" tabIndex={0} aria-label={title}>
      <table><thead><tr>{headers.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.slice(index*pageSize,(index+1)*pageSize).map(row)}</tbody>
        {total && <tfoot>{row(total,'total')}</tfoot>}
      </table>
    </div> : <p className="biz-note">Chưa có dòng phù hợp với lựa chọn này.</p>}
    {pages>1 && <div className="biz-page">
      <span>{fmt(rows.length)} dòng · Trang {index+1}/{pages}</span>
      <button type="button" aria-label="Trang trước" disabled={index===0} onClick={()=>setPage(index-1)}><ArrowLeft size={16}/></button>
      <button type="button" aria-label="Trang sau" disabled={index===pages-1} onClick={()=>setPage(index+1)}><ArrowRight size={16}/></button>
    </div>}
    {!noteFirst && <p className="biz-note">{note}</p>}
  </>;
}

function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download=filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}

function WorkbookButton({ctx, onForbidden}) {
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const current=useRef(null);
  useEffect(()=>()=>current.current?.abort(),[]);
  async function exportWorkbook() {
    if (current.current) return;
    const controller=new AbortController();
    current.current=controller;
    setLoading(true);
    setError('');
    try {
      const blob=await apiRequest(workbookPath(ctx),{signal:controller.signal,responseType:'blob'});
      if (controller.signal.aborted) return;
      if (!blob?.size || blob.type.split(';')[0] !== 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet') {
        throw new Error('Tệp báo cáo không hợp lệ. Hãy tải lại dữ liệu rồi thử xuất lại.');
      }
      download(blob,['Kinh-doanh',ctx.report.year,ctx.period||'luy-ke',ctx.mode].join('-')+'.xlsx');
    } catch (e) {
      if (controller.signal.aborted) return;
      if (e.status===403) onForbidden(e.message);
      else setError(e.message);
    } finally {
      current.current=null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  return <>
    <button type="button" className="biz-accent" disabled={loading} onClick={exportWorkbook}
      title="Xuất doanh thu và sản lượng theo kỳ, dùng số gốc Bravo">
      <FileSpreadsheet size={16}/>{loading?'Đang xuất…':'Xuất Excel'}
    </button>
    {error && <p className="biz-error" role="alert">{error}</p>}
  </>;
}

function ReportTable({ctx,tab,busy,onForbidden}) {
  const choices = views[tab].filter(([id]) => id!=='unitTons' || ctx.hasUnits);
  const [selected, setSelected] = useState(choices[0][0]);
  const [combined, setCombined] = useState(false);
  const [view,title] = choices.find(([id])=>id===selected) || choices[0];
  const model = businessTable(ctx, view, combined);
  const heading = title + (combined && view==='items' ? ' · Gộp 001 và 002' : '');
  function exportCsv() {
    const csv = businessCsv(model, [heading,ctx.name,modeNames[ctx.mode],ctx.asOf, 'Tiền tính bằng đồng']);
    const filename = ['Kinh-doanh',ctx.report.year,ctx.period||'luy-ke',view,ctx.mode].join('-')+'.csv';
    download(new Blob([csv],{type:'text/csv;charset=utf-8'}),filename);
  }
  return <section className="biz-block">
    <div className="biz-row">
      <div className="biz-choice" role="group" aria-label="Bảng chi tiết">{choices.map(([id,text])=>
        <button type="button" key={id} aria-pressed={view===id} onClick={()=>setSelected(id)}>{text}</button>)}</div>
      <div className="biz-actions">
        <button type="button" onClick={()=>window.print()} title="In trang hiện tại"><Printer size={16}/>In trang</button>
        <button type="button" disabled={busy || !model.rows.length} onClick={exportCsv}><ArrowDownToLine size={16}/>Xuất CSV</button>
        {!busy && <WorkbookButton key={[ctx.period,ctx.mode].join(':')} ctx={ctx} onForbidden={onForbidden}/>}
      </div>
    </div>
    <p className="biz-export-note">Excel gồm doanh thu và sản lượng từ số gốc Bravo, chưa cộng điều chỉnh. CSV chỉ xuất bảng đang xem.</p>
    <div className="biz-row biz-caption">
      <h2>{heading} · {ctx.name}</h2>
      {view==='items' && <label><input type="checkbox" checked={combined} onChange={(e)=>setCombined(e.target.checked)}/> Xem chung 001 và 002</label>}
    </div>
    <Table model={model} title={heading} noteFirst={tab==='volume'} key={[view,ctx.mode,ctx.period,combined].join(':')}/>
  </section>;
}

function Workspace({snapshot, user, onSave, busy, onReload, error, onForbidden}) {
  const {report, adjustments, can_manage: manage} = snapshot;
  const [activeTab,setTab] = useState('revenue');
  const [period,setPeriod] = useState('');
  const [filter,setFilter] = useState('posted');
  const allowedTabs=tabs.filter(([id])=>manage || id!=='adjustments');
  const tab=allowedTabs.some(([id])=>id===activeTab)?activeTab:'revenue';
  const mode=tab==='adjustments'?'posted':filter;
  const ctx=selectReport(snapshot,period,mode);
  const pending=adjustments.filter((a)=>a.status==='pending' && (!ctx.period||String(a.month)===ctx.period)).length;
  return <>
    <div className="biz-row biz-head">
      <div><h1><BriefcaseBusiness size={24} aria-hidden="true"/>Kinh doanh</h1>
        <p>Hóa đơn Bravo · Cập nhật lúc {ctx.asOf} · Đơn vị tiền tệ VND</p></div>
      <div className="biz-actions">
        <label>Kỳ báo cáo <select aria-label="Kỳ báo cáo" value={ctx.period} disabled={busy} onChange={(e)=>setPeriod(e.target.value)}>
          <option value="">Tất cả {ctx.periods.length} tháng · {report.year}</option>
          {ctx.periods.map(({month})=><option key={month} value={month}>{monthLabel(month)}/{report.year}</option>)}
        </select></label>
        <button type="button" disabled={busy} onClick={onReload} title="Cập nhật từ Bravo nếu đã đến hạn"><RefreshCw size={16}/>Tải lại</button>
      </div>
    </div>
    {error && <p className="biz-error" role="alert">{error}</p>}
    {snapshot.refresh_status==='failed' && <p className="biz-error" role="alert">Chưa cập nhật được Bravo. Đang giữ bản gần nhất lúc {ctx.asOf}. Vui lòng thử lại sau một phút.</p>}
    {snapshot.refresh_status==='busy' && <p className="biz-note" role="status">Đang cập nhật Bravo. Hãy tải lại sau ít phút để xem kết quả.</p>}
    {snapshot.refresh_status==='year' && <p className="biz-note" role="status">Chưa có hóa đơn năm mới. Đang xem báo cáo năm {report.year}.</p>}
    <div className="biz-row biz-switch">
      <div className="biz-choice" role="group" aria-label="Báo cáo Kinh doanh">
        {allowedTabs.map(([id,name,Icon])=>
          <button key={id} disabled={busy} type="button" aria-pressed={tab===id} onClick={()=>setTab(id)}>
            <Icon size={17}/>{name}{id==='adjustments' && pending>0 && <span className="biz-badge">{pending}</span>}
          </button>)}
      </div>
      {tab!=='adjustments' && <label>Trạng thái hóa đơn <select value={mode} onChange={(e)=>setFilter(e.target.value)}>
        {Object.entries(modeNames).map(([key,name])=><option key={key} value={key}>{name}</option>)}
      </select></label>}
    </div>
    <Metrics items={cards(ctx,tab)}/>
    {tab==='revenue' && ctx.revenueNotes.warning && <p role="status" className="biz-warning">
      <CircleAlert aria-hidden="true" size={17}/>{ctx.revenueNotes.warning}
    </p>}
    {tab!=='adjustments' && <>
      <Trend ctx={ctx} tab={tab} onSelect={setPeriod}/>
      <ReportTable ctx={ctx} tab={tab} key={tab} busy={busy} onForbidden={onForbidden}/>
    </>}
    {manage && <div hidden={tab!=='adjustments'}><BusinessAdjustments user={user} report={report}
      period={ctx.period} adjustments={adjustments} onSave={onSave} busy={busy} readOnly={readOnlyPreview}/></div>}
  </>;
}

export default function Business({ user, onBusy }) {
  const [snapshot,setSnapshot] = useState(null);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const current=useRef(null);
  const reload=useCallback(async () => {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    setBusy(true);
    setError('');
    try {
      const data = await apiRequest('/business/report',{signal:controller.signal});
      if (!data?.report?.months?.length || !Array.isArray(data.adjustments)) throw new Error('Dữ liệu Kinh doanh chưa đúng cấu trúc.');
      if (!controller.signal.aborted) setSnapshot(data);
    } catch (e) {
      if (!controller.signal.aborted) {
        setSnapshot(null);
        setError(e.message);
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  },[]);
  useEffect(()=>{
    reload();
    return ()=>current.current?.abort();
  },[reload]);
  function forbidden(message) {
    setSnapshot(null);
    setError(message);
  }
  async function save(payload,id) {
    if (readOnlyPreview || busy || !snapshot.can_manage) throw new Error('Hiện chưa thể ghi thay đổi.');
    setBusy(true);
    onBusy(true);
    const key=snapshot.report.report_id;
    try {
      const path='/business/adjustments'+(id?'/'+id+'/decision':'');
      const saved=await apiRequest(path,{method:'POST',body:{...payload,report_id:key}});
      if (!saved.id || saved.report_id!==key) throw new Error('Vui lòng tải lại để kiểm tra trạng thái đề nghị.');
      setSnapshot((old)=>({...old,adjustments:[saved,...old.adjustments.filter((v)=>v.id!==saved.id)]}));
    } catch (e) {
      if (e.status===403) forbidden(e.message);
      throw e;
    } finally {
      onBusy(false);
      setBusy(false);
    }
  }
  return <div className="biz-root" aria-busy={busy}>
    {snapshot ? <Workspace key={snapshot.report.report_id} snapshot={snapshot} user={user}
      onSave={save} onReload={reload} onForbidden={forbidden} busy={busy} error={error}/> :
      error ? <div className="biz-block biz-empty" role="alert"><CircleAlert size={28}/><h2>Chưa tải được báo cáo Kinh doanh</h2>
        <p>{error}</p><button type="button" onClick={reload}>Thử lại</button></div> : <p role="status">Đang tải báo cáo Kinh doanh…</p>}
  </div>;
}
