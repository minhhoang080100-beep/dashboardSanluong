import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowLeft, ArrowRight, BriefcaseBusiness, CalendarClock, ChartNoAxesCombined, CircleAlert, ClipboardCheck, FilePenLine, Package, Printer, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api-client';
import { readOnlyPreview } from '../preview/preview-mode';
import { businessCsv, businessTable, formatValue as fmt, monthLabel, selectReport, signed } from '../business-report';
import BusinessAdjustments from './BusinessAdjustments';
import './Business.css';

const tabs = [
  ['revenue', 'Doanh thu', ChartNoAxesCombined],
  ['volume', 'Sản lượng', Package],
  ['checks', 'Đối chiếu', ClipboardCheck],
  ['provisional', 'Kỳ chưa có Excel', CalendarClock],
  ['adjustments', 'Điều chỉnh', FilePenLine],
];
const views = {
  revenue: [['items','Theo khoản mục'], ['goods','Theo mặt hàng'], ['units','Theo đơn vị'], ['months','Theo tháng']],
  volume: [['throughput','Theo tháng'], ['cargo','Theo mặt hàng Excel'], ['invoiceTons','Theo hóa đơn Bravo'], ['weight','Kiểm tra trọng lượng Bravo']],
  provisional: [['months','Theo tháng'], ['goods','Theo mặt hàng'], ['invoiceTons','Theo hóa đơn Bravo']],
  checks: [['evidence','Phân tích chênh lệch'], ['ledger','Đối chiếu ba nguồn'], ['vat','Thuế VAT'], ['c5','Bến số 5'], ['shifts','Khác khoản mục'], ['issues','Dòng cần kiểm tra']],
};
const noLedger = new Set(['ledger','c5','shifts','issues','evidence','cargo']);
const modeNames = { posted:'Đã hạch toán', issued:'Chỉ đã phát hành' };
const pageSize = 30;
const color = (n) => n > 0 ? 'biz-up' : n < 0 ? 'biz-down' : '';
const dataTime = (ctx) => (ctx.provisional && ctx.report.provisionalAsOf) || ctx.report.asOf;

function Metrics({items}) {
  return <div className="biz-metrics" aria-live="polite">{items.map(([name, number, detail, cls]) =>
    <div className="biz-metric" key={name}>
      <span>{name}</span><strong className={cls}>{number}</strong><small>{detail}</small>
    </div>)}</div>;
}

function cards(ctx, tab) {
  const {mode, net, vat, excel, delta, docs, lines, plus, taxPlus, tons, teu, stats, audit} = ctx;
  const add = (list, field) => list.reduce((s, item) => s + item[field], 0);
  if (tab === 'provisional') return [
    ['Bravo trước VAT', fmt(net), 'Đồng · tạm tính'],
    ['VAT Bravo', fmt(vat), 'Đồng · tạm tính'],
    ['Tổng sau VAT', fmt(net+vat), 'Đồng · tạm tính'],
    ['Chứng từ', fmt(docs), fmt(lines)+' dòng hóa đơn'],
  ];
  if (tab === 'volume') return [
    ['Thông qua', fmt(tons), 'Tấn · Excel tổng hợp'],
    ['Container', fmt(teu), 'TEU · Excel sản lượng'],
    ['Bốc xếp', fmt(ctx.months.reduce((n,m) => n+m.ref.handling,0)), 'Tấn · chỉ tiêu riêng'],
    ['Có nguy cơ tính lặp', fmt(add(stats,'repeatTons')), 'Chứng từ lặp tấn qua dịch vụ'],
  ];
  if (tab === 'checks') return [
    ['Bravo trước VAT',fmt(net),'Đồng · số gốc'],
    ['Excel trước VAT',fmt(excel),'Đồng · Phòng Kinh doanh'],
    ['Chênh trước VAT',signed(delta),'Đồng · Bravo trừ Excel',color(delta)],
    ['Chênh VAT',signed(vat-ctx.excelTax),fmt(add(audit,'vatOnlyCount'))+' chứng từ chỉ có thuế',color(vat-ctx.excelTax)],
  ];
  const active = mode === 'posted';
  return [
    ['Bravo trước VAT',fmt(net),fmt(docs)+' chứng từ · '+fmt(lines)+' dòng'],
    [active?'Đã duyệt trước VAT':'Excel trước VAT', active?signed(plus):fmt(excel),
      active?fmt(ctx.changes.length)+' khoản · VAT '+signed(taxPlus):'Đồng · Phòng Kinh doanh'],
    [active?'Sau duyệt trước VAT':'VAT Bravo',fmt(active?net+plus:vat),
      active?'Chênh gốc so với Excel '+signed(delta):'Số gốc đã phát hành'],
    ['Tổng sau VAT',fmt(net+vat+plus+taxPlus),'Bao gồm '+fmt(vat+taxPlus)+' đồng VAT'],
  ];
}

function Trend({ctx, tab, onSelect}) {
  const {periods, mode, period} = ctx;
  const volume = tab === 'volume', compare = tab === 'checks';
  const data = periods.map((m) => ({
    month: String(m.month),
    value: volume ? m.ref.throughput : compare ? m[mode].net - m.ref.net : m[mode].net,
  }));
  const peak = Math.max(1,...data.map((d) => Math.abs(d.value)));
  const chosen = data.find((d) => d.month === period) || data.reduce((a,b) => Math.abs(a.value) >= Math.abs(b.value) ? a : b);
  return <section className="biz-block biz-trend">
    <div className="biz-row">
      <h2>{volume ? 'Sản lượng thông qua' : compare ? 'Chênh gốc trước VAT' : 'Doanh thu Bravo trước VAT'}</h2>
      <span>{period ? '' : compare?'Lệch lớn nhất · ':'Cao nhất · '}{monthLabel(chosen.month)} &nbsp;
        <b>{compare?signed(chosen.value):fmt(chosen.value)} {volume?'tấn':'đ'}</b>
      </span>
    </div>
    <div className="biz-bars" role="group" aria-label="Lọc theo tháng">
      {data.map(({month,value}) => {
        const title = monthLabel(month) + ' · ' + fmt(value) + (volume?' tấn':' đồng');
        return <button key={month} type="button" title={title} aria-label={title} aria-pressed={period===month}
          onClick={()=>onSelect(period===month?'':month)}>
          <span><i className={value<0?'negative':''} style={{height:Math.abs(value)*100/peak+'%',minHeight:value?2:0}} /></span>
          <b>{month.padStart(2,'0')}</b>
        </button>;
      })}
    </div>
    <small>{compare?'Cam khi Bravo thấp hơn Excel, xanh khi cao hơn. ':''}Chọn cột để xem một tháng, chọn lại để xem cả kỳ.</small>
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

function ReportTable({ctx,tab}) {
  const hasLedger = ctx.months.every((m)=>m.ledger);
  const choices = views[tab].filter(([id]) => hasLedger || !noLedger.has(id));
  const [selected, setSelected] = useState(choices[0][0]);
  const [combined, setCombined] = useState(false);
  const [onlyPriority, setOnlyPriority] = useState(true);
  const [view,title] = choices.find(([id])=>id===selected) || choices[0];
  const model = businessTable(ctx, view, combined);
  if (view==='issues' && onlyPriority) model.rows=model.rows.filter((r)=>r[4]!=='Bốc xếp chưa tách dịch vụ container 001.');
  const heading = title + (combined && view==='items' ? ' · Gộp 001 và 002' : '')
    + (ctx.provisional ? ' · Tạm tính, chưa có Excel' : '');
  function download() {
    const csv = businessCsv(model, [heading,ctx.name,modeNames[ctx.mode],dataTime(ctx), 'Tiền tính bằng đồng']);
    const url = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');
    a.href=url;
    a.download=[ctx.provisional?'Kinh-doanh-tam-tinh':'Kinh-doanh',ctx.report.year,ctx.period||'luy-ke',view,ctx.mode].join('-')+'.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  return <section className="biz-block">
    <div className="biz-row">
      <div className="biz-choice" role="group" aria-label="Bảng chi tiết">{choices.map(([id,text])=>
        <button type="button" key={id} aria-pressed={view===id} onClick={()=>setSelected(id)}>{text}</button>)}</div>
      <div className="biz-actions">
        <button type="button" onClick={()=>window.print()} title="In trang hiện tại"><Printer size={16}/>In trang</button>
        <button className="biz-accent" type="button" disabled={!model.rows.length} onClick={download}><ArrowDownToLine size={16}/>Xuất CSV</button>
      </div>
    </div>
    <div className="biz-row biz-caption">
      <h2>{heading} · {ctx.name}</h2>
      {view==='items' && <label><input type="checkbox" checked={combined} onChange={(e)=>setCombined(e.target.checked)}/> Xem chung 001 và 002</label>}
      {view==='issues' && <label><input type="checkbox" checked={onlyPriority} onChange={(e)=>setOnlyPriority(e.target.checked)}/> Ẩn cảnh báo chưa tách container</label>}
    </div>
    <Table model={model} title={heading} noteFirst={view==='invoiceTons'} key={[view,ctx.mode,ctx.period,combined,onlyPriority].join(':')}/>
  </section>;
}

function Workspace({snapshot, user, onSave, busy, onReload, error}) {
  const {report, adjustments, can_manage: manage} = snapshot;
  const [activeTab,setTab] = useState('revenue');
  const [period,setPeriod] = useState('');
  const [provisionalPeriod,setProvisionalPeriod] = useState('');
  const [filter,setFilter] = useState('posted');
  const allowedTabs=tabs.filter(([id])=>(manage || id!=='adjustments') && (id!=='provisional' || report.provisional?.length));
  const tab=allowedTabs.some(([id])=>id===activeTab)?activeTab:'revenue';
  const provisional=tab==='provisional';
  const changePeriod=provisional?setProvisionalPeriod:setPeriod;
  const mode=tab==='adjustments'?'posted':filter;
  const ctx=selectReport(snapshot,provisional?provisionalPeriod:period,mode,provisional);
  const pending=adjustments.filter((a)=>a.status==='pending' && (!period||String(a.month)===period)).length;
  return <>
    <div className="biz-row biz-head">
      <div><h1><BriefcaseBusiness size={24} aria-hidden="true"/>Kinh doanh</h1>
        <p>{provisional?'Bravo tạm tính':'Bravo và Excel'} · Bản dữ liệu lúc {dataTime(ctx)} · Đơn vị tiền tệ VND</p></div>
      <div className="biz-actions">
        <label>Kỳ báo cáo <select aria-label="Kỳ báo cáo" value={ctx.period} disabled={busy} onChange={(e)=>changePeriod(e.target.value)}>
          <option value="">Tất cả {ctx.periods.length} tháng · {report.year}</option>
          {ctx.periods.map(({month})=><option key={month} value={month}>{monthLabel(month)}/{report.year}</option>)}
        </select></label>
        <button type="button" disabled={busy} onClick={onReload} title="Đọc lại báo cáo và kiểm tra kỳ Bravo tạm tính nếu đã đến hạn"><RefreshCw size={16}/>Tải lại</button>
      </div>
    </div>
    {error && <p className="biz-error" role="alert">{error}</p>}
    {snapshot.refresh_status==='failed' && <p className="biz-error" role="alert">Chưa cập nhật được kỳ Bravo tạm tính. Đang giữ bản gần nhất lúc {report.provisionalAsOf || report.asOf}. Vui lòng thử lại sau một phút.</p>}
    {snapshot.refresh_status==='busy' && <p className="biz-note" role="status">Đang cập nhật Bravo. Hãy tải lại sau ít phút để xem kết quả.</p>}
    {snapshot.refresh_status==='year' && <p className="biz-note" role="status">Đang xem báo cáo năm {report.year}. Cần nạp kỳ đối chiếu của năm hiện tại để cập nhật từ Bravo.</p>}
    <div className="biz-row biz-switch">
      <div className="biz-choice" role="group" aria-label="Báo cáo Kinh doanh">
        {allowedTabs.map(([id,name,Icon])=>
          <button key={id} disabled={busy} type="button" aria-pressed={tab===id} onClick={()=>setTab(id)}>
            <Icon size={17}/>{name}{id==='adjustments' && pending>0 && <span className="biz-badge">{pending}</span>}
          </button>)}
      </div>
      {tab!=='adjustments' && <label>Chứng từ Bravo <select value={mode} onChange={(e)=>setFilter(e.target.value)}>
        {Object.entries(modeNames).map(([key,name])=><option key={key} value={key}>{name}</option>)}
      </select></label>}
    </div>
    {provisional && <p className="biz-note" role="status"><strong>Số tạm tính từ Bravo.</strong> Các tháng này có thể chưa đủ chứng từ và chưa có Excel đối chiếu. Số liệu được theo dõi riêng, chưa cộng vào kỳ đã đối chiếu và chưa áp dụng điều chỉnh.</p>}
    <Metrics items={cards(ctx,tab)}/>
    {tab!=='adjustments' && <>
      <Trend ctx={ctx} tab={tab} onSelect={changePeriod}/>
      <ReportTable ctx={ctx} tab={tab} key={tab}/>
    </>}
    {manage && <div hidden={tab!=='adjustments'}><BusinessAdjustments user={user} report={report}
      period={period} adjustments={adjustments} onSave={onSave} busy={busy} readOnly={readOnlyPreview}/></div>}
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
      if (e.status===403) { setSnapshot(null);setError(e.message); }
      throw e;
    } finally {
      onBusy(false);
      setBusy(false);
    }
  }
  return <div className="biz-root" aria-busy={busy}>
    {snapshot ? <Workspace key={snapshot.report.report_id} snapshot={snapshot} user={user}
      onSave={save} onReload={reload} busy={busy} error={error}/> :
      error ? <div className="biz-block biz-empty" role="alert"><CircleAlert size={28}/><h2>Chưa tải được báo cáo Kinh doanh</h2>
        <p>{error}</p><button type="button" onClick={reload}>Thử lại</button></div> : <p role="status">Đang tải báo cáo Kinh doanh…</p>}
  </div>;
}
