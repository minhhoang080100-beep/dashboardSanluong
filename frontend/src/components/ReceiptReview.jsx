import { useImperativeHandle, useRef, useState } from 'react';
import { ChevronDown, CircleAlert, Search } from 'lucide-react';
import { filterReviewRows, formatDate, formatNumber, REVIEW_ISSUES } from '../dashboard-data';
import './ReceiptReview.css';

const PAGE_SIZE = 10;

function ReceiptTable({ rows }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label="Bảng phiếu cần đối chiếu">
    <table className="receipt-table" role="table">
      <caption className="sr-only">Phiếu cần đối chiếu theo xí nghiệp và ngày ca</caption>
      <thead role="rowgroup"><tr role="row">
        {['Mã phiếu / ngày ca', 'Xí nghiệp / chuyến', 'Mặt hàng', 'Số lượng', 'Khối lượng nguồn', 'Tấn đã tính', 'DWT', 'Cần đối chiếu'].map((title) =>
          <th key={title} scope="col" role="columnheader">{title}</th>)}
      </tr></thead>
      <tbody role="rowgroup">{rows.map((row) => <tr role="row" key={`${row.terminal_id}/${row.id}`}>
        <th scope="row" role="rowheader">{row.operation_code || `ID ${row.id}`}<small>{formatDate(row.operation_day)}</small></th>
        <td role="cell" data-label="Xí nghiệp / chuyến"><span>{row.terminal_name}<small>{row.voyage_id ? `Chuyến ${row.voyage_id}` : 'Chưa rõ chuyến'}</small></span></td>
        <td role="cell" data-label="Mặt hàng">{row.cargo_name}</td>
        <td role="cell" data-label="Số lượng">{formatNumber(row.quantity)} {row.quantity_unit}</td>
        <td role="cell" data-label="Khối lượng nguồn"><span>{row.native_weight === null ? 'Trống' : formatNumber(row.native_weight)} {row.unit_code}
          {row.issues.includes('unknown_unit') && row.unit_id != null && <small>ID {row.unit_id}</small>}
        </span></td>
        <td role="cell" data-label="Tấn đã tính">{formatNumber(row.tonnage)}</td>
        <td role="cell" data-label="DWT">{formatNumber(row.vessel_dwt)}</td>
        <td role="cell" data-label="Cần đối chiếu"><span>{row.issues.map((issue) =>
          <span key={issue} className={issue === 'over_dwt' ? 'receipt-over-dwt' : undefined}>{REVIEW_ISSUES[issue]}</span>)}
          {row.review_note && <small>{row.review_note}</small>}
        </span></td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function ReceiptDetails({ review, initialIssue }) {
  const [selectedIssue, setSelectedIssue] = useState(initialIssue);
  const [query, setQuery] = useState('');
  const [requestedPage, setPage] = useState(1);
  const issue = review.counts[selectedIssue] ? selectedIssue : 'all';
  const matches = filterReviewRows(review.rows, issue, query);
  const pages = Math.ceil(matches.length / PAGE_SIZE);
  const page = Math.min(requestedPage, pages || 1);
  const first = (page - 1) * PAGE_SIZE;
  return <>
    <div className="receipt-tools">
      <label>Lọc theo lý do
        <select value={issue} onChange={(event) => { setSelectedIssue(event.target.value); setPage(1); }}>
          <option value="all">Tất cả ({formatNumber(review.total)})</option>
          {Object.entries(REVIEW_ISSUES).filter(([key]) => review.counts[key] > 0).map(([key, label]) =>
            <option key={key} value={key}>{label} ({formatNumber(review.counts[key])})</option>)}
        </select>
      </label>
      <label>Tìm phiếu
        <span className="receipt-search"><Search size={16} aria-hidden="true" />
          <input type="search" value={query} placeholder="Mã phiếu, chuyến, xí nghiệp, mặt hàng…" onChange={(event) => { setQuery(event.target.value); setPage(1); }} />
        </span>
      </label>
      <div className="receipt-pages">
        <span role="status">{matches.length ? `${first + 1}–${Math.min(first + PAGE_SIZE, matches.length)} / ${formatNumber(matches.length)} phiếu` : review.truncated ? 'Không có phiếu phù hợp trong phần đã tải' : 'Không có phiếu phù hợp'}</span>
        {pages > 1 && <>
          <button type="button" className="button" aria-label="Trang phiếu trước" disabled={page <= 1} onClick={() => setPage(page - 1)}>Trước</button>
          <button type="button" className="button" aria-label="Trang phiếu sau" disabled={page >= pages} onClick={() => setPage(page + 1)}>Sau</button>
        </>}
      </div>
    </div>
    <p className="receipt-hint">Mỗi phiếu có thể có nhiều lý do. Dấu “—” là giá trị chưa xác định.
      {review.truncated && <strong> Chỉ tra cứu được {formatNumber(review.rows.length)} trong {formatNumber(review.total)} phiếu. Chọn kỳ ngắn hơn hoặc từng xí nghiệp để xem thêm.</strong>}
    </p>
    {matches.length > 0 && <ReceiptTable rows={matches.slice(first, first + PAGE_SIZE)} />}
  </>;
}

export default function ReceiptReview({ review, ref }) {
  const [selection, setSelection] = useState(null);
  const toggle = useRef(null);
  const expanded = Boolean(selection);
  useImperativeHandle(ref, () => ({
    openAll(issue = 'all') {
      // Start at the first page, including after an earlier search or DWT filter.
      setSelection((previous) => ({ issue, revision: (previous?.revision || 0) + 1 }));
      toggle.current?.focus({ preventScroll: true });
      toggle.current?.scrollIntoView({ block: 'center' });
    },
  }), []);
  if (!review?.total) return null;
  const overDwt = review.counts.over_dwt > 0;
  return <section className={`receipt-review${overDwt ? ' receipt-critical' : ''}`} aria-labelledby="receipt-heading">
    <div className="receipt-summary">
      <CircleAlert size={19} aria-hidden="true" />
      <div>
        <h2 id="receipt-heading">{overDwt ? `${formatNumber(review.counts.over_dwt)} phiếu ghi khối lượng vượt trọng tải tàu (DWT)` : `${formatNumber(review.total)} phiếu cần đối chiếu`}</h2>
        {overDwt && <p>Tổng đã bao gồm {formatNumber(review.over_dwt_tonnage)} tấn từ các phiếu này. Cần kiểm tra phiếu cân và thông tin tàu trước khi chốt.</p>}
      </div>
      <button ref={toggle} type="button" className="button" aria-controls="receipt-details" aria-expanded={expanded}
        onClick={() => setSelection(expanded ? null : { issue: overDwt ? 'over_dwt' : 'all', revision: 0 })}>
        {expanded ? 'Thu gọn' : overDwt ? 'Xem phiếu vượt DWT' : 'Xem phiếu'}<ChevronDown size={16} aria-hidden="true" />
      </button>
    </div>
    <div id="receipt-details" hidden={!expanded}>{expanded && <ReceiptDetails key={selection.revision} review={review} initialIssue={selection.issue} />}</div>
  </section>;
}
