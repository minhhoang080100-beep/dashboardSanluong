import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Search } from 'lucide-react';
import { apiRequest } from '../api-client';
import { formatValue as fmt, invoiceLabels, sites } from '../business-report';
import './BusinessInvoices.css';

const reasons = {
  all: 'Tất cả các dòng',
  unknown: 'Chưa xác định mặt hàng',
  inferred: 'Suy ra từ mô tả hoặc dịch vụ',
  alias: 'Khớp mã ngoài danh mục',
  direct: 'Có mã mặt hàng Bravo',
  service: 'Dịch vụ không gắn mặt hàng',
};

const issues = {
  unrecognized_code: 'Mã nhóm hàng chưa ghép được với danh mục',
  adjustment: 'Cần kiểm tra hóa đơn được điều chỉnh',
  status: 'Trạng thái hóa đơn chưa cho phép suy ra mặt hàng',
  values: 'Số lượng hoặc thành tiền trống, bằng 0 hoặc âm',
  ambiguous: 'Có mã chưa khớp, diễn giải ngoại lệ hoặc nhiều mặt hàng',
  no_description: 'Thiếu cả mã nhóm hàng và diễn giải',
  unmatched: 'Dịch vụ và diễn giải chưa đủ để xác định mặt hàng',
};

const reviewGroups = {
  all: 'Tất cả lý do',
  unmatched: 'Thiếu căn cứ xác định hàng',
  ambiguous: 'Có nhiều khả năng hoặc ngoại lệ',
  adjustment: 'Hóa đơn điều chỉnh',
  values: 'Kiểm tra số lượng hoặc tiền',
  vat_only: 'Chỉ phát sinh VAT',
  zero: 'Số lượng, tiền và VAT đều bằng 0',
  other: 'Kiểm tra mã hoặc trạng thái',
};

function InvoiceReview({ result, busy, change }) {
  const summary = result.review_summary;
  if (!summary?.all) return null;
  const current = summary[result.review_group];
  return <div className="inv-review">
    <label>Lý do cần kiểm tra
      <select value={result.review_group} disabled={busy} onChange={event => change(event.target.value)}>
        {Object.entries(reviewGroups).map(([id, label]) => summary[id] &&
          <option key={id} value={id}>{label} ({fmt(summary[id].lines)})</option>)}
      </select>
    </label>
    {current && <div aria-live="polite">
      <strong>{fmt(current.lines)} dòng trên tất cả các trang</strong>
      <span>Trước VAT {fmt(current.net)} đ</span>
      <span>VAT {fmt(current.vat)} đ</span>
    </div>}
  </div>;
}

function Line({ line }) {
  const status = invoiceLabels[line.status] ?? 'Chưa rõ trạng thái';
  return <tr>
    <th scope="row">
      {line.number || 'Trống số HĐĐT'}
      <small>{line.date.split('-').reverse().join('/')} · {sites[line.unit]}</small>
      <small>{status}</small>
      {line.line_ref && <small>Mã dòng <b>{line.line_ref}</b> · Dòng {line.ordinal}</small>}
    </th>
    <td data-label="Dịch vụ" className="biz-text">
      {line.service || 'Thiếu tên dịch vụ'}
      {line.service_id != null && <small>Mã dịch vụ {line.service_id}</small>}
      <small>{line.category || 'Chưa rõ khoản mục'}</small>
      {line.vat_mismatch && <small className="inv-flag">Chứng từ lệch VAT</small>}
    </td>
    <td data-label="Mặt hàng" className="biz-text">
      {line.cargo || reasons[line.classification]}
      {line.classification === 'unknown'
        ? <small className="inv-flag">{['vat_only', 'zero'].includes(line.review_group)
          ? reviewGroups[line.review_group] : issues[line.reason] ?? 'Chưa đủ căn cứ để gắn mặt hàng'}</small>
        : line.cargo && <small>{reasons[line.classification]}</small>}
    </td>
    <td data-label="Số lượng">{fmt(line.quantity)} {line.uom}</td>
    <td data-label="Trước VAT">{fmt(line.net)}</td>
    <td data-label="VAT">{fmt(line.vat)}</td>
  </tr>;
}

function SearchPanel({ ctx, missingOnly, onForbidden }) {
  const [classification, setClassification] = useState(missingOnly ? 'unknown' : 'all');
  const [lookup, setLookup] = useState('invoice');
  const [services, setServices] = useState('');
  const byDocument = lookup === 'document';
  const byLine = lookup === 'line';
  const [serial, setSerial] = useState('');
  const [number, setNumber] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(null);

  useEffect(() => () => active.current?.abort(), []);

  function reset() {
    setResult(null);
    setError('');
  }

  async function search(page, revision = result?.revision, reviewGroup = result?.review_group) {
    if (active.current) return;
    const value = number.trim();
    const series = serial.trim();
    const codes = services.trim() ? services.split(',').map(code => code.trim()) : [];
    if (codes.length > 20 || codes.some(code => !/^[1-9][0-9]{0,9}$/.test(code) || Number(code) > 2147483647)) {
      setError('Nhập tối đa 20 mã dịch vụ bằng số nguyên dương, cách nhau bằng dấu phẩy.');
      return;
    }
    if (byLine && !/^[a-fA-F0-9]{12}$/.test(value)) {
      setError('Nhập đủ 12 ký tự của mã dòng trên bảng rà soát.');
      return;
    }
    if (byDocument && (!/^[a-zA-Z0-9._/-]{1,20}$/.test(series) || !/^[0-9]{1,20}$/.test(value) || /^0+$/.test(value))) {
      setError('Nhập ký hiệu và số chứng từ Bravo. Số chứng từ phải là số nguyên dương.');
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setError('');
    setBusy(true);
    try {
      const body = {
        report_id: ctx.report.report_id, mode: ctx.mode, month: Number(ctx.period || 0), page,
        ...(byDocument ? { document_number: value, document_serial: series.toUpperCase() }
          : byLine ? { line_ref: value.toUpperCase() } : { number: value }),
        ...(codes.length ? { service_ids: [...new Set(codes.map(Number))] } : {}),
        classification, revision,
        ...(reviewGroup && reviewGroup !== 'all' ? { review_group: reviewGroup } : {}),
      };
      const data = await apiRequest('/business/invoices/search', {
        method: 'POST', signal: controller.signal, body,
      });
      if (data?.report_id !== body.report_id || data.page !== page || !Array.isArray(data.lines)
          || (body.review_group && body.review_group !== data.review_group)
          || (body.line_ref && data.lines.some(line => line.line_ref !== body.line_ref))
          || (body.service_ids && data.lines.some(line => !body.service_ids.includes(line.service_id)))
          || !data.revision || (body.revision && body.revision !== data.revision)) {
        throw new Error('Dữ liệu tra cứu đã thay đổi. Vui lòng tải lại báo cáo.');
      }
      if (!controller.signal.aborted) setResult(data);
    } catch (e) {
      if (controller.signal.aborted) return;
      setResult(null);
      if (e.status === 401 || e.status === 403) return onForbidden(e.message);
      if (e.status === 422) setError(byDocument ? 'Kiểm tra tháng, ký hiệu và số chứng từ Bravo.'
        : byLine ? 'Kiểm tra kỳ báo cáo và mã dòng.' : 'Kiểm tra kỳ báo cáo và số hóa đơn điện tử.');
      else setError(e.status || !e.code ? e.message : 'Chưa kết nối được máy chủ. Hãy thử tra cứu lại.');
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  return <>
    <form className="biz-row inv-search" onSubmit={(event) => {
      event.preventDefault();
      setResult(null);
      search(1, null);
    }}>
      <label>Phân loại
        <select disabled={busy} value={classification} onChange={event => {
          setClassification(event.target.value);
          setServices('');
          reset();
        }}>
          {Object.entries(reasons).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <label>Tra theo
        <select disabled={busy} value={lookup} onChange={event => {
          setLookup(event.target.value);
          setNumber('');
          setSerial('');
          reset();
        }}>
          <option value="invoice">Hóa đơn điện tử</option>
          <option value="document">Chứng từ Bravo</option>
          <option value="line">Mã dòng rà soát</option>
        </select>
      </label>
      {byDocument && <label>Ký hiệu
        <input type="text" maxLength={20} size={12} autoComplete="off" placeholder="Ký hiệu gốc"
          disabled={busy} value={serial} onChange={event => {
            setSerial(event.target.value);
            reset();
          }}/>
      </label>}
      <label>{byDocument ? 'Số chứng từ Bravo' : byLine ? 'Mã dòng' : 'Số hóa đơn điện tử'}
        <input type="text" maxLength={byDocument ? 20 : byLine ? 12 : 50} autoComplete="off" inputMode={byDocument ? 'numeric' : 'text'}
          placeholder={byDocument ? 'Nhập số chứng từ' : byLine ? '12 ký tự trên bảng rà soát' : 'Để trống để xem tất cả'}
          disabled={busy} value={number} onChange={event => {
            setNumber(event.target.value);
            reset();
          }}/>
      </label>
      <label>Mã dịch vụ
        <input type="text" maxLength={240} autoComplete="off" placeholder="Ví dụ 871, 1938"
          disabled={busy} value={services} onChange={event => {
            setServices(event.target.value);
            reset();
          }}/>
      </label>
      <button className="biz-accent" disabled={busy} type="submit">
        <Search size={16} aria-hidden="true"/>{busy ? 'Đang tra cứu…' : 'Tra cứu'}
      </button>
    </form>
    <p className="inv-help">{byLine
      ? 'Mã dòng dùng để tra cứu trong kỳ đang chọn. Đối chiếu thêm ngày và số tiền với chứng từ gốc.'
      : byDocument
      ? 'Nhập cả ký hiệu và số chứng từ vì nhiều ký hiệu có thể dùng cùng một số. Chọn “Tất cả các dòng” để xem các dịch vụ đi kèm.'
      : 'Để trống số để xem cả các dòng thiếu số hóa đơn điện tử. Nếu biết số chứng từ, chọn “Chứng từ Bravo”.'}
      {' '}Có thể lọc nhiều mã dịch vụ, cách nhau bằng dấu phẩy.</p>
    {error && <p role="alert" className="biz-error">{error}</p>}
    {result && <div aria-busy={busy}>
      <InvoiceReview result={result} busy={busy} change={group => search(1, null, group)} />
      <div className="biz-page inv-pagination">
        <span role="status">{result.total
          ? fmt(result.total) + ' dòng · Trang ' + result.page + '/' + result.pages
          : 'Không có dòng phù hợp.'}</span>
        {result.pages > 1 && <>
          <button type="button" aria-label="Trang hóa đơn trước" disabled={busy || result.page <= 1}
            onClick={() => search(result.page-1)}><ArrowLeft size={16}/></button>
          <button type="button" aria-label="Trang hóa đơn sau" disabled={busy || result.page >= result.pages}
            onClick={() => search(result.page+1)}><ArrowRight size={16}/></button>
        </>}
      </div>
      {!!result.lines.length && <div className="biz-scroll" role="region" aria-label="Chi tiết hóa đơn" tabIndex={0}>
        <table>
          <thead><tr>{['Hóa đơn', 'Dịch vụ', 'Mặt hàng', 'Số lượng', 'Trước VAT', 'VAT'].map(title =>
            <th key={title} scope="col">{title}</th>)}</tr></thead>
          <tbody>{result.lines.map((line, i) => <Line key={i} line={line}/>)}</tbody>
        </table>
      </div>}
    </div>}
  </>;
}

export default function BusinessInvoices({ ctx, missingOnly = false, onForbidden, enabled }) {
  const block = useRef(null);
  useEffect(() => {
    if (missingOnly) block.current?.scrollIntoView({ block: 'center' });
  }, [missingOnly]);
  return <section ref={block} className="biz-block biz-invoices">
    <h2>Tra cứu dòng hóa đơn · {ctx.name}</h2>
    {enabled
      ? <SearchPanel key={[ctx.report.report_id, ctx.asOf, ctx.period, ctx.mode, missingOnly].join(':')}
          ctx={ctx} missingOnly={missingOnly} onForbidden={onForbidden}/>
      : <p className="inv-help">Chỉ có số tổng hợp. Tra cứu từng dòng cần kết nối trực tiếp với Bravo và báo cáo đã cập nhật.</p>}
  </section>;
}
