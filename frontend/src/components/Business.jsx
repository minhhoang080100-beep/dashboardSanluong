import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowLeft, ArrowRight, BriefcaseBusiness, ChartNoAxesCombined, ChevronRight, LayoutGrid, ReceiptText, Weight, CircleAlert, FilePenLine, FileSpreadsheet, Package, Printer, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api-client';
import { todayInVietnam } from '../dashboard-data';
import { readOnlyPreview } from '../preview/preview-mode';
import { businessCsv, businessSelection, businessTable, invoiceCounts, formatValue as fmt, monthLabel, monthTons, selectReport, signed, sites, workbookPath } from '../business-report';
import BusinessSpecs from './BusinessSpecs';
import BusinessArchive from './BusinessArchive';
import BusinessInvoices from './BusinessInvoices';
import BusinessAdjustments from './BusinessAdjustments';
import './Business.css';

const tabs = [
  ['overview', 'Tổng quan', LayoutGrid],
  ['revenue', 'Doanh thu', ChartNoAxesCombined],
  ['volume', 'Tấn dịch vụ', Weight],
  ['goods', 'Mặt hàng', Package],
  ['invoices', 'Hóa đơn', ReceiptText],
  ['adjustments', 'Điều chỉnh', FilePenLine],
];
const views = {
  revenue: [['items','Theo khoản mục'], ['units','Theo đơn vị'], ['months','Theo tháng']],
  volume: [['invoiceTons','Theo mặt hàng'], ['unitTons','Theo xí nghiệp'], ['monthlyTons','Theo tháng']],
  goods: [['groups','Theo nhóm hàng'], ['types','Theo loại hàng'], ['sources','Tên Bravo'], ['missing','Chưa xác định'], ['methods','Cách phân loại']],
  invoices: [['statuses','Theo trạng thái']],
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
  const service = ['Tấn dịch vụ', fmt(tons), 'Theo hóa đơn, có thể tính lặp'];
  const invoices = ['Số chứng từ',fmt(docs),fmt(lines)+' dòng hóa đơn'];
  const sourceTotal = ['Tổng sau VAT',fmt(net+vat),'Bao gồm '+fmt(vat)+' đồng VAT'];
  if (tab === 'overview') return [
    ['Bravo trước VAT',fmt(net),'Đồng · Số gốc trên hóa đơn'],
    service, invoices, sourceTotal,
  ];
  if (tab === 'goods' && ctx.goodsPaths) {
    const g = ctx.goodsPaths;
    return [original,
      ['Đã phân nhóm hàng',fmt(g.assigned),fmt(g.assignedLines)+' dòng · trước VAT'],
      ['Chờ bổ sung quy cách',fmt(g.review),fmt(g.reviewLines)+' dòng đã có tên Bravo'],
      ['Chưa xác định mặt hàng',fmt(ctx.missing),fmt(ctx.missingLines)+' dòng thiếu mặt hàng'],
    ];
  }
  if (tab === 'goods') return [
    original, service,
    ['Chưa xác định mặt hàng',fmt(ctx.missingLines),'Dòng hóa đơn trong kỳ'],
    ['Giá trị chưa phân loại',fmt(ctx.missing),'Đồng trước VAT'],
  ];
  if (tab === 'invoices') {
    const counts = invoiceCounts(ctx);
    return [original, invoices, ['Đã phát hành',fmt(counts.issued),'Chứng từ trong kỳ'],
      ['Trống số HĐĐT',fmt(counts.missing),'Trong số đã phát hành']];
  }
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
    invoices,
  ];
}

function Trend({ctx, tab, onSelect, embedded}) {
  const {mode} = ctx;
  const periods = ctx.quarter ? ctx.months : ctx.periods;
  const period = ctx.quarter ? '' : ctx.period;
  const volume = tab === 'volume';
  const data = periods.map((m) => ({
    month: String(m.month), value: volume ? monthTons(m[mode]) : m[mode].net,
  }));
  const valid = data.filter((d) => d.value != null);
  const peak = Math.max(1,...valid.map((d) => Math.abs(d.value)));
  const chosen = period ? data.find((d) => d.month === period) : valid.reduce((a,b) => !a || b.value > a.value ? b : a, null);
  const Heading = embedded ? 'h3' : 'h2';
  return <section className={embedded?'biz-trend':'biz-block biz-trend'}>
    <div className="biz-row">
      <Heading className={embedded?'biz-small-caption':''}>{volume ? 'Tấn dịch vụ trên hóa đơn' : 'Doanh thu Bravo trước VAT'}</Heading>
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

function Overview({ctx, navigate, pending, manage}) {
  const [tons,setTons] = useState(false);
  const units = businessTable(ctx,'units');
  const highlights = businessTable(ctx,'items').rows.filter((r) => r[1] != null)
    .sort((a,b) => Math.abs(b[1])-Math.abs(a[1])).slice(0,5);
  const max = Math.max(1, ...highlights.map((r) => Math.abs(r[1])));
  const {taxMismatch,vatDelta} = ctx.revenueNotes;
  const numbers = invoiceCounts(ctx).missing;
  const issues = [
    ctx.goodsPaths?.reviewLines > 0 && ['goods','pending',fmt(ctx.goodsPaths.reviewLines)+' dòng chờ xác nhận quy cách',fmt(ctx.goodsPaths.review)+' đ trước VAT'],
    ctx.missingLines > 0 && ['goods','missing',fmt(ctx.missingLines)+' dòng chưa rõ mặt hàng',fmt(ctx.missing)+' đ trước VAT'],
    numbers > 0 && ['invoices','statuses',fmt(numbers)+' chứng từ trống số HĐĐT','Trong số đã phát hành'],
    manage && pending > 0 && ['adjustments','',fmt(pending)+' điều chỉnh chờ duyệt','Xem đề nghị trong kỳ'],
    ctx.unknownQty > 0 && ['volume','invoiceTons',fmt(ctx.unknownQty)+' dòng thiếu số lượng','Chưa ghi nhận số tấn'],
    ctx.repeatTons > 0 && ['volume','invoiceTons',fmt(ctx.repeatTons)+' chứng từ có thể lặp tấn','Cùng lô hàng qua nhiều dịch vụ'],
    taxMismatch > 0 && ['invoices','statuses',fmt(taxMismatch)+' chứng từ lệch VAT',
      vatDelta == null ? 'Xem chi tiết hóa đơn' : signed(vatDelta)+' đồng so với VAT đầu chứng từ'],
  ].filter(Boolean);
  return <div className="biz-overview">
    <section className="biz-block biz-trends">
      <div className="biz-row">
        <h2>Diễn biến theo tháng</h2>
        <div className="biz-choice" role="group" aria-label="Chỉ tiêu biểu đồ">
          <button type="button" aria-pressed={!tons} onClick={()=>setTons(false)}>Trước VAT</button>
          <button type="button" aria-pressed={tons} onClick={()=>setTons(true)}>Tấn hóa đơn</button>
        </div>
      </div>
      <Trend ctx={ctx} tab={tons?'volume':'revenue'} onSelect={(month)=>navigate({month})} embedded/>
    </section>
    <section className="biz-block biz-checks">
      <h2><CircleAlert size={18}/> Cần chú ý</h2>
      {issues.length ? issues.map(([tab,view,title,description]) =>
        <button key={title} type="button" onClick={()=>navigate({tab,view})}>
          <span><b>{title}</b><small>{description}</small></span><ChevronRight size={16}/>
        </button>) : <p className="biz-note">Chưa ghi nhận cảnh báo trong kỳ.</p>}
    </section>
    <section className="biz-block biz-ranking">
      <div className="biz-row"><h2>Khoản mục lớn nhất</h2>
        <button type="button" className="biz-link" onClick={()=>navigate({tab:'revenue',view:'items'})}>
          Xem tất cả <ArrowRight size={15}/>
        </button>
      </div>
      <p>Doanh thu gốc trước VAT · Đồng</p>
      {highlights.length ? highlights.map(([label,value])=>
        <div key={label}><span>{label}</span><b className={value<0?'biz-down':''}>{fmt(value)}</b>
          <i aria-hidden="true"><i style={{width:Math.abs(value)*100/max+'%'}}/></i></div>) :
        <p>Chưa có khoản mục trong kỳ.</p>}
    </section>
    <section className="biz-block biz-ranking">
      <div className="biz-row"><h2>Theo đơn vị</h2>
        <button type="button" className="biz-link" onClick={()=>navigate({tab:'revenue',view:'units'})}>
          Chi tiết <ArrowRight size={15}/>
        </button>
      </div>
      <p>Doanh thu gốc trước VAT · Đồng</p>
      {units.rows.map(([label,value])=>
        <div key={label}><span>{label}</span><b className={value<0?'biz-down':''}>{fmt(value)}</b></div>)}
      <small>Cửa Lò bao gồm Bến số 5. Thu nhập khác chưa phân bổ cho từng đơn vị.</small>
    </section>
  </div>;
}

function Table({model, title, rowAction}) {
  const [page, setPage] = useState(0);
  const region=useRef(null);
  const {rows, headers, total, note, signs} = model;
  const pages = Math.ceil(rows.length / pageSize);
  const index = Math.min(page,Math.max(0,pages-1));
  function turn(next) {
    setPage(next);
    region.current?.focus({preventScroll:true});
    region.current?.scrollIntoView({block:'start'});
  }
  const row = (cells,key) => {
    const action = key!=='total' && rowAction(cells);
    return <tr key={key}>{cells.map((x,i) => i===0
    ? <th scope="row" key={i}>{action ?
      <button type="button" className="biz-cell-link" onClick={action}>{x}<ChevronRight size={15}/></button> : x}</th>
    : <td key={i} data-label={headers[i]} className={typeof x === 'string' ? 'biz-text' : signs.includes(i) ? color(x) : ''}>
      {signs.includes(i) ? signed(x) : fmt(x)}
    </td>)}</tr>;
  };
  return <>
    {rows.length ? <div ref={region} className="biz-scroll" role="region" tabIndex={0} aria-label={title}>
      <table><thead><tr>{headers.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.slice(index*pageSize,(index+1)*pageSize).map(row)}</tbody>
        {total && <tfoot>{row(total,'total')}</tfoot>}
      </table>
    </div> : <p className="biz-note">Chưa có dòng phù hợp với lựa chọn này.</p>}
    {pages>1 && <div className="biz-page">
      <span>{fmt(rows.length)} dòng · Trang {index+1}/{pages}</span>
      <button type="button" aria-label="Trang trước" disabled={index===0} onClick={()=>turn(index-1)}><ArrowLeft size={16}/></button>
      <button type="button" aria-label="Trang sau" disabled={index===pages-1} onClick={()=>turn(index+1)}><ArrowRight size={16}/></button>
    </div>}
    <details className="biz-evidence">
      <summary>Giải thích số liệu</summary>
      <p className="biz-note">{note}</p>
    </details>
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

function focusSelection(group) {
  requestAnimationFrame(()=>{
    const target=group.current?.querySelector('[aria-pressed="true"]');
    target?.focus({preventScroll:true});
    target?.scrollIntoView({block:'nearest'});
  });
}

function MissingGoodsSummary({ctx,canReview,canLookup,canConfirm}) {
  // Restrict the existing service-tonnage calculation to unclassified lines.
  // Only the quantity is available by unit, never prorate the invoice amount.
  const audit = ctx.missingByMonth.filter(g => g?.lines).map(g => ({goods: {'': g}}));
  const {total} = businessTable({audit}, 'unitTons');
  const units = Object.entries(sites).map(([key,label],i) => [key,label,total?.[i+1]])
    .filter(([, , value]) => Number.isFinite(value));
  return <aside className="biz-missing" aria-label="Chi tiết nhóm chưa xác định mặt hàng">
    {units.length > 0 ? <>
      <h3>Tấn dịch vụ đã ghi nhận của nhóm chưa xác định</h3>
      <dl>{units.map(([key,label,value]) =>
        <div key={key}><dt>{label}{key==='cl' && ' (gồm Cầu 5)'}</dt><dd>{fmt(value)} tấn</dd></div>
      )}</dl>
      <p>Một lô hàng có thể có nhiều dịch vụ. Không cộng số tấn này vào sản lượng thông qua.</p>
    </> : <p>Chưa đủ dữ liệu để tách tấn dịch vụ theo đơn vị cho nhóm này.</p>}
    {!canLookup && !canConfirm && <p className="biz-missing-access">
      {canReview ? 'Bản tổng hợp chưa hỗ trợ xem từng dòng. Cần kết nối trực tiếp với Bravo và cập nhật báo cáo để tra cứu hóa đơn.'
        : 'Bạn có quyền xem số tổng hợp. Để tra cứu từng dòng hóa đơn, hãy liên hệ quản trị viên phụ trách cả hai xí nghiệp.'}
    </p>}
  </aside>;
}

function ReportTable({ctx,tab,selection,navigate,busy,canReview,canLookup,canConfirm}) {
  const controls=useRef(null);
  const choices = tab==='goods' && !ctx.goodsPaths
    ? [['goods','Theo mặt hàng'], ...views.goods.slice(3)]
    : views[tab].filter(([id]) => id!=='unitTons' || ctx.hasUnits);
  const [combined, setCombined] = useState(false);
  const [view,title] = choices.find(([id])=>id===selection.view) || choices[0];
  const isGoods = ['groups','types','sources'].includes(view);
  const group = isGoods && view!=='groups' ? selection.group : '';
  const kind = group && view==='sources' ? selection.kind : '';
  const model = businessTable(ctx, view, combined, {group,kind});
  const heading = (view==='missing' ? 'Mặt hàng chưa xác định theo tháng' :
    view==='methods' ? 'Căn cứ phân loại bổ sung' : isGoods ? [title,group,kind].filter(Boolean).join(' · ') : title) + (combined && view==='items' ? ' · Gộp 001 và 002' : '');
  function exportCsv() {
    const csv = businessCsv(model, [heading,ctx.name,modeNames[ctx.mode],ctx.asOf, 'Tiền tính bằng đồng']);
    const filename = ['Kinh-doanh',ctx.report.year,ctx.period||'luy-ke',view,ctx.mode].join('-')+'.csv';
    download(new Blob([csv],{type:'text/csv;charset=utf-8'}),filename);
  }
  function drill(next) {
    navigate(next);
    focusSelection(controls);
  }
  function rowAction([label,parent,count]) {
    if (label==='Chưa xác định mặt hàng' && (isGoods || view==='goods' || view==='methods')) {
      return ()=>{
        navigate({view:'missing'});
        focusSelection(controls);
      };
    }
    if (view==='groups' && (parent!=null || ctx.goodsPaths.types[label]?.length)) return ()=>drill({view:'types',group:label});
    if (view==='types' && count!=null) return ()=>drill({view:'sources',group:parent,kind:label});
    if (view==='missing' && (canLookup || canConfirm)) {
      const item = ctx.months.find((m)=>monthLabel(m.month)===label);
      if (item) return ()=>navigate(canLookup
        ? {tab:'invoices', month:String(item.month), view:'missingOnly'}
        : {month:String(item.month), view:'confirm'});
    }
    return null;
  }
  return <section className="biz-block biz-details">
    <div className={choices.length>1 ? 'biz-row' : 'biz-row biz-caption biz-single'}>
      {choices.length>1 ? <div ref={controls} className="biz-choice" role="group" aria-label="Bảng chi tiết">{choices.map(([id,text])=>
        <button type="button" key={id} aria-pressed={view===id} onClick={()=>navigate({view:id})}>{text}</button>)}</div> :
        <h2>{heading} · {ctx.name}</h2>}
      <div className="biz-actions">
        <button type="button" onClick={()=>window.print()} title="In trang hiện tại"><Printer size={16}/>In trang</button>
        <button type="button" disabled={busy || !model.rows.length} onClick={exportCsv} title="Chỉ xuất bảng này, gồm tất cả các trang">
          <ArrowDownToLine size={16}/>Xuất CSV
        </button>
      </div>
    </div>
    {choices.length>1 && <div className="biz-row biz-caption">
      <h2>{heading} · {ctx.name}</h2>
      {view==='items' && <label><input type="checkbox" checked={combined} onChange={(e)=>setCombined(e.target.checked)}/> Xem chung 001 và 002</label>}
      {view==='missing' && ctx.missingLines>0 && canLookup &&
        <button type="button" disabled={busy} className="biz-accent biz-missing-lookup" onClick={()=>navigate({tab:'invoices',view:'missingOnly'})}>
          <ReceiptText size={16} aria-hidden="true"/>Tra cứu {fmt(ctx.missingLines)} dòng hóa đơn
        </button>}
    </div>}
    {isGoods && <div className="biz-goods-info">
      {group && <div className="biz-row biz-actions">
        <button type="button" className="biz-link" onClick={()=>drill(kind ? {view:'types',group} : {view:'groups'})}>
          <ArrowLeft size={15}/>{kind ? 'Các loại trong '+group : 'Tất cả nhóm hàng'}
        </button>
        <button type="button" onClick={()=>drill({view})}>Bỏ lọc</button>
      </div>}
      {view==='groups' && <p>Chọn nhóm để xem loại hàng. Dấu gạch ngang cho biết chưa có dữ liệu đủ căn cứ. Các khoản ngoài 5 nhóm vẫn nằm trong tổng Bravo.</p>}
      {view==='types' && <p>Chọn loại hàng để xem tên gốc trên Bravo.</p>}
      {group==='Chờ xác nhận' && <p>Đá và quặng chưa rõ loại được giữ riêng. Phân bón thiếu quy cách chưa xếp vào hàng bao.</p>}
      {group && <p>CSV xuất phần đang xem. Excel gồm toàn bộ kỳ đã chọn.</p>}
    </div>}
    {view==='missing' && ctx.missingLines>0 && <MissingGoodsSummary ctx={ctx} canReview={canReview} canLookup={canLookup} canConfirm={canConfirm}/>}
    {view==='methods' && <p className="biz-advice">Chỉ gồm các dòng cần phân loại thêm. Mỗi dòng đã được tính trong bảng mặt hàng. Cần kiểm tra các dòng suy ra trước khi chốt.</p>}
    <div className={view==='groups' ? 'biz-goods-groups' : undefined}>
      <Table model={model} title={heading} rowAction={rowAction} key={[view,ctx.mode,ctx.period,combined,group,kind].join(':')}/>
    </div>
  </section>;
}

function preferenceKey(user) {
  return 'port-business-view-'+user.id;
}
function initialView(snapshot, user, request) {
  if (request) {
    const selection=businessSelection(snapshot, request);
    return selection.view==='pending' && selection.tab==='goods'
      ? {...selection, view:'types', group:'Chờ xác nhận'} : selection;
  }
  let saved;
  try { saved=JSON.parse(sessionStorage.getItem(preferenceKey(user))); } catch { /* Private browser. */ }
  return businessSelection(snapshot, saved?.year===snapshot.report.year ? saved : null);
}

function BusinessYear({snapshot, busy, onYear}) {
  const {report, available_years: years = [report.year], active_year: active = report.year} = snapshot;
  const [custom,setCustom] = useState(false);
  if (!snapshot.can_read_history && years.length < 2) return null;
  const previous = snapshot.can_read_history
    ? Array.from({length:5}, (_,i)=>active - i - 1).filter(y=>y>=1900 && !years.includes(y)) : [];
  if (custom) return <form className="biz-year-input" onSubmit={event=>{
    event.preventDefault();
    const year = Number(event.currentTarget.elements.year.value);
    setCustom(false);
    if (year!==report.year) onYear(year===active?null:year);
  }}>
    <label>Năm <input name="year" type="number" aria-label="Nhập năm kinh doanh" min={1900}
      max={active} required disabled={busy} defaultValue={active-6}/></label>
    <button type="submit" disabled={busy}>Xem</button>
    <button type="button" onClick={()=>setCustom(false)}>Hủy</button>
  </form>;
  return <label>Năm <select aria-label="Năm kinh doanh" disabled={busy} value={report.year}
    onChange={e=>e.target.value==='older' ? setCustom(true) : onYear(Number(e.target.value)===active ? null : Number(e.target.value))}>
    {years.map(y=><option key={y} value={y}>{y}</option>)}
    {previous.length>0 && <optgroup label="Tra cứu từ Bravo">
      {previous.map(y=><option key={y} value={y}>{y}</option>)}
    </optgroup>}
    {snapshot.can_read_history && active>=1906 && <option value="older">Năm khác…</option>}
  </select></label>;
}

function MonthActions({ctx, navigate, view}) {
  return <div className="biz-row biz-quarter-actions">
    <strong>{view==='confirm'?'Xác nhận mặt hàng':view==='specs'?'Bổ sung quy cách':'Thao tác chi tiết'} theo tháng</strong>
    <div className="biz-actions">{ctx.months.map(({month})=><button type="button" key={month}
      onClick={()=>navigate({month:String(month), ...(view?{view}:{})})}>{monthLabel(month)}</button>)}</div>
  </div>;
}

function RefreshReminder({due}) {
  const [ready,setReady]=useState(false);
  useEffect(()=>{
    const delay=Date.parse(due)-Date.now();
    if (!Number.isFinite(delay)) return;
    const timer=setTimeout(()=>setReady(true),Math.max(0,delay));
    return ()=>clearTimeout(timer);
  },[due]);
  if (!ready) return null;
  return <p className="biz-note" role="status">Đã đến kỳ cập nhật Bravo. Hoàn tất thao tác đang nhập rồi chọn “Tải lại” để xem bản mới nhất.</p>;
}

function Workspace({snapshot, user, initialSelection, onSave, onSaveSpecs, onArchive, busy, onReload, onYear, error, onForbidden}) {
  const {report, adjustments, can_manage: manage} = snapshot;
  const [selection,setSelection] = useState(()=>initialView(snapshot,user,initialSelection));
  const allowedTabs=tabs.filter(([id])=>manage || id!=='adjustments');
  const tab=allowedTabs.some(([id])=>id===selection.tab)?selection.tab:'overview';
  const mode=tab==='adjustments'?'posted':selection.mode;
  const ctx=selectReport(snapshot,selection.month,mode);
  const pending=adjustments.filter((a)=>a.report_id===report.report_id && a.status==='pending' && ctx.months.some(m=>m.month===a.month)).length;
  const canLookup=manage && snapshot.can_lookup_invoices===true;
  const specs=tab==='goods' && ctx.goodsPaths && snapshot.can_edit_specs && (!snapshot.historical || snapshot.year_state?.open) && !readOnlyPreview;
  const confirming=selection.view==='confirm';
  const editing=specs && !ctx.quarter && (selection.view==='specs' || confirming);
  const switchBar=useRef(null);

  function navigate(next) {
    if (busy) return;
    setSelection((old)=>({...old, ...(next.tab || next.view ? {group:'',kind:''} : {}), ...(next.tab ? {view:''} : {}), ...next,
      ...(next.view==='pending' ? {view:'types', group:'Chờ xác nhận'} : {}), unavailable:false}));
    if (next.tab && next.view!=='missingOnly') focusSelection(switchBar);
  }

  useEffect(()=>{
    const saved={year:report.year, tab, month:ctx.period, mode:selection.mode, view:selection.view};
    try { sessionStorage.setItem(preferenceKey(user),JSON.stringify(saved)); } catch { /* Optional preference. */ }
  },[user,report.year,tab,ctx.period,selection.mode,selection.view]);

  return <>
    <div className="biz-row biz-head">
      <div><h1><BriefcaseBusiness size={24} aria-hidden="true"/>Kinh doanh</h1>
        <p>Bravo · {ctx.asOf} · VND</p></div>
      <div className="biz-actions">
        <BusinessYear snapshot={snapshot} busy={busy} onYear={year=>onYear(year,{tab,mode})}/>
        <label>Kỳ báo cáo <select aria-label="Kỳ báo cáo" value={ctx.period} disabled={busy} onChange={(e)=>navigate({month:e.target.value})}>
          <option value="">Tất cả {ctx.periods.length} tháng · {report.year}</option>
          {ctx.quarters.map(q=><option key={q.value} value={q.value}>{q.label}/{report.year}</option>)}
          {ctx.periods.map(({month})=><option key={month} value={month}>{monthLabel(month)}/{report.year}</option>)}
        </select></label>
        {tab!=='adjustments' && <label>Trạng thái hóa đơn <select aria-label="Trạng thái hóa đơn" value={mode} disabled={busy} onChange={(e)=>navigate({mode:e.target.value})}>
          {Object.entries(modeNames).map(([key,name])=><option key={key} value={key}>{name}</option>)}
        </select></label>}
        <button type="button" disabled={busy} onClick={()=>{if (editing) navigate({view:'groups'}); onReload();}} aria-label="Tải lại" title={snapshot.historical?'Đọc lại bản lưu':'Cập nhật từ Bravo nếu đã đến hạn'}><RefreshCw size={16}/><span>Tải lại</span></button>
        {tab!=='adjustments' && !busy && <WorkbookButton key={[ctx.period,ctx.mode,report.report_id,ctx.specRevision].join(':')} ctx={ctx} onForbidden={onForbidden}/>}
      </div>
    </div>
    <p className="biz-print-context">{ctx.name} · {modeNames[ctx.mode]} · {allowedTabs.find(([id])=>id===tab)[1]}</p>
    {error && <p className="biz-error" role="alert">{error}</p>}
    {snapshot.historical && <BusinessArchive key={snapshot.year_state?.revision}
      snapshot={snapshot} busy={busy || editing} onAction={onArchive}/>}
    {(selection.unavailable || selection.month!==ctx.period) && <p className="biz-warning" role="status">Kỳ đã chọn chưa có dữ liệu Bravo. Đang xem {ctx.name}.</p>}
    {snapshot.refresh_due_at && ['current','updated','reloaded'].includes(snapshot.refresh_status) &&
      <RefreshReminder key={snapshot.refresh_due_at} due={snapshot.refresh_due_at}/>}
    {snapshot.refresh_status==='failed' && <p className="biz-error" role="alert">Chưa cập nhật được Bravo. Đang giữ bản gần nhất lúc {ctx.asOf}. Vui lòng thử lại sau một phút.</p>}
    {snapshot.refresh_status==='busy' && <p className="biz-note" role="status">Đang cập nhật Bravo. Hãy tải lại sau ít phút để xem kết quả.</p>}
    {snapshot.refresh_status==='year' && <p className="biz-note" role="status">Chưa có hóa đơn năm mới. Đang xem báo cáo năm {report.year}.</p>}
    <div className="biz-row biz-switch" ref={switchBar}>
      <div className="biz-choice" role="group" aria-label="Báo cáo Kinh doanh">
        {allowedTabs.map(([id,name,Icon])=>
          <button key={id} disabled={busy} type="button" aria-pressed={tab===id} onClick={()=>navigate({tab:id})}>
            <Icon size={17} aria-hidden="true"/>{name}{id==='adjustments' && pending>0 && <span className="biz-badge">{pending}</span>}
          </button>)}
      </div>
      {tab!=='adjustments' && <small>Excel gồm doanh thu theo khoản mục, theo mặt hàng và tấn dịch vụ, chưa cộng điều chỉnh.</small>}
    </div>
    <Metrics items={cards(ctx,tab)}/>
    {ctx.changes.length>0 && tab!=='adjustments' && <p className="biz-export-scope">Tệp Excel luôn dùng số gốc trước điều chỉnh.</p>}
    {tab==='overview' && ctx.changes.length>0 &&
      <div className="biz-row biz-correction">Sau duyệt trước VAT · {fmt(ctx.net+ctx.plus)} đồng ({signed(ctx.plus)} đồng)
        <button className="biz-link" type="button" onClick={()=>navigate({tab:'revenue'})}>Xem doanh thu <ArrowRight size={15}/></button></div>}
    {tab==='overview' && <Overview ctx={ctx} navigate={navigate} pending={pending} manage={manage}/>}
    {tab==='volume' && <p className="biz-advice">Số tấn trên hóa đơn có thể lặp khi cùng một lô hàng dùng nhiều dịch vụ. Xem sản lượng thông qua trong mục Khai thác.</p>}
    {specs && !editing && <div className="spec-entries">
      <div className="biz-row spec-entry">
        <div><strong>{fmt(ctx.goodsPaths.reviewLines)} dòng chờ xác nhận quy cách</strong>
          <p className="biz-note">Đã bổ sung quy cách cho {fmt(ctx.goodsPaths.namedSupplementedLines)} dòng có tên Bravo.</p></div>
        {ctx.quarter ? <MonthActions ctx={ctx} navigate={navigate} view="specs"/> :
          <button className="biz-accent" type="button" disabled={busy} onClick={()=>navigate({view:'specs'})}>
            <FilePenLine size={16}/>Bổ sung quy cách</button>}
      </div>
      <div className="biz-row spec-confirm-entry">
        <div><strong>{fmt(ctx.missingLines)} dòng chưa xác định mặt hàng</strong>
          <p className="biz-note">Đã xác nhận {fmt(ctx.goodsPaths.missingSupplementedLines)} dòng.
            {ctx.missingLines>0 && selection.view!=='missing'
              ? <> <button type="button" className="biz-link" disabled={busy} onClick={()=>navigate({view:'missing'})}>Xem theo tháng<ChevronRight size={15} aria-hidden="true"/></button></>
              : ' Có thể xem lại, sửa hoặc hủy.'}</p></div>
        {ctx.quarter ? <MonthActions ctx={ctx} navigate={navigate} view="confirm"/> :
          <button className="biz-accent" type="button" disabled={busy} onClick={()=>navigate({view:'confirm'})}>
            <Package size={16}/>Xác nhận mặt hàng</button>}
      </div>
    </div>}
    {editing && <BusinessSpecs key={[selection.view,ctx.period,mode,report.report_id,snapshot.year_state?.revision].join(':')} ctx={ctx}
      archiveRevision={snapshot.year_state?.revision}
      queue={confirming?'missing':'spec'} ready={confirming?snapshot.confirmation_ready:snapshot.spec_ready}
      onClose={()=>navigate({view:'groups'})} onSave={onSaveSpecs} onForbidden={onForbidden} busy={busy}/>}
    {!specs && tab==='goods' && ctx.missingLines>0 && selection.view!=='missing' &&
      <button type="button" className="biz-attention" onClick={()=>navigate({view:'missing'})}>
        <CircleAlert size={17}/><span>{fmt(ctx.missingLines)} dòng thiếu mặt hàng · Xem theo tháng</span><ArrowRight size={17}/>
      </button>}
    {tab==='invoices' && ctx.revenueNotes.warning && <p role="status" className="biz-warning">
      <CircleAlert aria-hidden="true" size={17}/>{ctx.revenueNotes.warning}
    </p>}
    {(tab==='volume' || tab==='revenue') && <Trend ctx={ctx} tab={tab} onSelect={(month)=>navigate({month})}/>}
    {!editing && views[tab] && <ReportTable ctx={ctx} tab={tab} key={tab} busy={busy} selection={selection} navigate={navigate}
      canReview={manage || specs} canLookup={canLookup} canConfirm={specs && snapshot.confirmation_ready}/>}
    {ctx.quarter && manage && (tab==='adjustments'||(tab==='invoices' && canLookup)) && <MonthActions ctx={ctx} navigate={navigate}/>}
    {tab==='invoices' && manage && !ctx.quarter && <BusinessInvoices key={[ctx.period,mode,report.report_id,selection.view].join(':')} ctx={ctx}
      enabled={canLookup} onForbidden={onForbidden} missingOnly={selection.view==='missingOnly'}/>}
    {manage && !ctx.quarter && <div hidden={tab!=='adjustments'}><BusinessAdjustments user={user} report={report}
      period={ctx.period} adjustments={adjustments} onSave={onSave} busy={busy} readOnly={readOnlyPreview}/></div>}
  </>;
}

export default function Business({ user, onBusy, initialSelection }) {
  const [request,setRequest] = useState(()=>({
    year:initialSelection?.year < Number(todayInVietnam().slice(0,4)) ? initialSelection.year : null,
    choice:initialSelection,
  }));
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
      const path = '/business/report'+(request.year ? '?year='+request.year : '');
      const data = await apiRequest(path,{signal:controller.signal});
      if (!data?.report?.months?.length || !Array.isArray(data.adjustments)) throw new Error('Dữ liệu Kinh doanh chưa đúng cấu trúc.');
      if (request.year && data.report.year!==request.year) throw new Error('Dữ liệu trả về không đúng năm đã chọn.');
      if (!controller.signal.aborted) setSnapshot(data);
    } catch (e) {
      if (!controller.signal.aborted) {
        setSnapshot(null);
        setError(e.message);
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  },[request.year]);
  useEffect(()=>{
    reload();
    return ()=>current.current?.abort();
  },[reload]);
  function changeYear(year, choice) {
    current.current?.abort();
    setError('');
    setSnapshot(null);
    setRequest({year,choice});
  }
  function forbidden(message) {
    setSnapshot(null);
    setError(message);
  }
  async function archive(action,reason) {
    const state=snapshot.year_state;
    if (readOnlyPreview || busy || !state?.can_manage || !snapshot.historical) return;
    setBusy(true);
    setError('');
    onBusy(true);
    try {
      const body={action,reason,year:snapshot.report.year,report_id:snapshot.report.report_id,
        revision:state.revision,spec_revision:snapshot.spec_revision};
      await apiRequest('/business/archive',{method:'POST',body,timeoutMs:75000});
      await reload();
    } catch (e) {
      if (e.status===403) forbidden(e.message);
      else setError(e.message);
    } finally {
      onBusy(false);
      setBusy(false);
    }
  }
  async function saveSpecs(payload) {
    const confirming=payload.view?.queue==='missing';
    if (readOnlyPreview || busy || !snapshot.can_edit_specs || (snapshot.historical && !snapshot.year_state?.open)
      || !(confirming?snapshot.confirmation_ready:snapshot.spec_ready)) throw new Error('Hiện chưa thể lưu thay đổi mặt hàng.');
    setBusy(true);
    onBusy(true);
    try {
      const data=await apiRequest('/business/goods/specs',{method:'POST',body:payload});
      if (data?.report?.report_id!==snapshot.report.report_id || !data.spec_revision || data.saved!==payload.selection.length) {
        throw new Error('Tải lại báo cáo để kiểm tra kết quả lưu.');
      }
      setSnapshot((old)=>({...old,report:data.report,spec_revision:data.spec_revision}));
      return data;
    } catch (e) {
      if (e.status===403) forbidden(e.message);
      throw e;
    } finally {
      onBusy(false);
      setBusy(false);
    }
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
    {snapshot ? <Workspace key={snapshot.report.year} snapshot={snapshot} user={user} onYear={changeYear}
      initialSelection={request.choice && {year:snapshot.report.year,...request.choice}}
      onSave={save} onSaveSpecs={saveSpecs} onArchive={archive} onReload={reload} onForbidden={forbidden} busy={busy} error={error}/> :
      error ? <div className="biz-block biz-empty" role="alert"><CircleAlert size={28}/><h2>Chưa tải được báo cáo Kinh doanh</h2>
        <p>{error}</p><button type="button" onClick={reload}>Thử lại</button>
        {request.year && <button type="button" onClick={()=>changeYear(null)}>Về báo cáo hiện hành</button>}</div>
        : <p role="status">Đang tải báo cáo Kinh doanh {request.year}…</p>}
  </div>;
}
