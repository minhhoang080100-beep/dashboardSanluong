import { useEffect, useState } from 'react';
import { ArrowUpRight, CircleAlert, ReceiptText, TriangleAlert, Wallet } from 'lucide-react';
import { apiRequest } from '../api-client.js';
import { formatNumber } from '../dashboard-data.js';
import { businessPeriod, businessSummary } from '../executive-report.js';

function useRevenue(user, filters, today, revision) {
  const period = businessPeriod(user, filters, today);
  const enabled = Boolean(period && !period.reason);
  const [result,setResult] = useState(null);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let current = true;
    apiRequest('/business/report',{signal:controller.signal})
      .then(snapshot => { if (current) setResult({snapshot,revision}); })
      .catch(() => { if (current && !controller.signal.aborted) setResult({error:true,revision}); });
    return () => { current=false;controller.abort(); };
  },[enabled,revision,user]);
  if (!enabled) return {reason:period?.reason};
  if (result?.revision !== revision) return {pending:true};
  if (result.error) return {reason:'Chưa tải được báo cáo Bravo.'};
  const summary = businessSummary(result.snapshot,period);
  return summary ? {summary,period} : {reason:'Bản tổng hợp Bravo chưa đủ dữ liệu đến cuối kỳ đã chọn.'};
}

function RevenueChart({summary, period, onBusiness}) {
  const [hover,setHover]=useState(null);
  const points=summary.trend;
  const selected=points.find(p=>p.month===(hover??period.month)) ?? points.at(-1);
  const max=Math.max(0,...points.map(p=>p.net)), min=Math.min(0,...points.map(p=>p.net));
  const scale=100/(max-min || 1), zero=-min*scale;
  return <article className="panel exec-revenue">
    <div className="panel-heading"><div>
      <h3>Doanh thu theo tháng</h3>
      <p>Bravo · Toàn công ty, gồm Cầu 5 · {period.year}</p>
    </div><button className="exec-link" type="button" onClick={()=>onBusiness(period)}>Chi tiết <ArrowUpRight size={14}/></button></div>
    <div className="exec-highlight">Tháng {selected.month}{selected.partial ? ' · Chưa chốt' : ''}<strong>{formatNumber(selected.net,0)} đ</strong></div>
    <div className="exec-bars" style={{'--zero':zero+'%'}} onMouseLeave={()=>setHover(null)}>
      {points.map(({month,net,partial})=><button key={month} type="button" className={month===selected.month?'current':''}
        aria-label={'Xem doanh thu tháng '+month+' năm '+period.year+', '+formatNumber(net,0)+' đồng'+(partial?', chưa chốt':'')}
        onPointerEnter={()=>setHover(month)} onFocus={()=>setHover(month)} onBlur={()=>setHover(null)}
        onClick={()=>onBusiness({...period,month})}>
        <span><i style={{bottom:(zero+Math.min(0,net)*scale)+'%',height:(Math.abs(net)*scale)+'%'}}
          className={net<0?'negative':''}/></span>{String(month).padStart(2,'0')}{partial?'*':''}
      </button>)}
    </div>
    <p className="exec-caption">{summary.stale?'Bản gần nhất':'Cập nhật'} lúc {summary.asOf} · Số gốc trước VAT{points.some(p => p.partial) ? ' · * Tháng chưa chốt' : ''}</p>
  </article>;
}

function TopCargo({rows,status}) {
  const cargo = rows.filter(r=>Number.isFinite(r.tonnage)).sort((a,b)=>b.tonnage-a.tonnage).slice(0,5);
  return <article className="panel exec-cargo">
    <div className="panel-heading"><div><h3>Mặt hàng dẫn đầu</h3><p>Theo tấn thông qua{status==='partial'?' · Tạm tính':''}</p></div>
      <a className="exec-link" href="#cargo">Tất cả <ArrowUpRight size={14}/></a></div>
    {!cargo.length && <p>Chưa có số tấn theo mặt hàng.</p>}
    {cargo.map((row,i)=><div className="exec-cargo-item" key={row.name+i}>
      <span>{String(i+1).padStart(2,'0')}</span><span>{row.name}</span><b>{formatNumber(row.tonnage)} t</b>
    </div>)}
  </article>;
}

export default function ExecutiveOverview({user,filters,today,revision,data,onBusiness,metrics,history,terminals,progress,receipts}) {
  const {summary,period,pending,reason}=useRevenue(user,filters,today,revision);
  const count=data?.meta.review?.total;
  const overweight=data?.meta.review?.counts?.over_dwt || 0;
  const showRevenue=summary||pending;
  return <div className="executive-home">
    <section className="exec-metrics" aria-label="Chỉ tiêu tổng quan">
      {metrics}
      {showRevenue ? <article className="exec-money">
        <div className="kpi-top"><span>Doanh thu trước VAT</span><Wallet size={17} aria-hidden="true"/></div>
        {pending ? <p role="status">Đang đọc Bravo…</p> : <>
          <button className="exec-money-value" type="button" onClick={()=>onBusiness(period)}
            aria-label={'Xem doanh thu đã hạch toán '+formatNumber(summary.net,0)+' đồng'}>
            {formatNumber(summary.net,0)} <span>đ</span>
          </button>
          <small>Bravo · Gồm Cầu 5{summary.trend.some(p => p.partial && p.month === period.last) ? ' · Chưa chốt' : ''}{summary.stale?' · Bản gần nhất':''}</small>
        </>}
      </article> : receipts}
    </section>
    {reason && <div className="exec-remark"><ReceiptText size={16} aria-hidden="true"/>{reason}
      <a className="exec-link" href="#business">Kinh doanh <ArrowUpRight size={14}/></a></div>}
    {(count>0||summary?.missingLines>0) && <div className="exec-attention">
      {count>0 && <a href="#data-quality"><TriangleAlert size={16} aria-hidden="true"/>{formatNumber(count,0)} phiếu cần đối chiếu{overweight > 0 && ' · ' + formatNumber(overweight,0) + ' vượt trọng tải tàu'} <ArrowUpRight size={14}/></a>}
      {summary?.missingLines>0 && <button type="button" onClick={()=>onBusiness({...period,tab:'goods',view:'missing'})}>
        <CircleAlert size={16} aria-hidden="true"/>{formatNumber(summary.missingLines,0)} dòng chưa rõ mặt hàng · {formatNumber(summary.missing,0)} đ trước VAT <ArrowUpRight size={14}/></button>}
    </div>}
    {progress}
    <div className="exec-pair">{history}{summary?<RevenueChart summary={summary} period={period} onBusiness={onBusiness}/>:terminals}</div>
    {data && <div className="exec-pair"><TopCargo rows={data.cargo} status={data.overview.tonnage_status}/>
      {summary?terminals:<div className="panel exec-links"><h3>Tra cứu khai thác</h3>
        <a href="#voyages">Chuyến tàu <ArrowUpRight size={16}/></a>
        <a href="#customers">Khách hàng <ArrowUpRight size={16}/></a>
        <a href="#data-quality">Kiểm tra dữ liệu <ArrowUpRight size={16}/></a></div>}
    </div>}
  </div>;
}
