import { useId, useState } from 'react';
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ChartColumn, ChartLine } from 'lucide-react';
import { formatNumber, isNumber } from '../dashboard-data';

const metricNames = { tonnage: 'Tấn', teu: 'TEU' };

function HistoryPoint({ cx, cy, payload, points, color, onInspect }) {
  if (!Number.isFinite(cx) || !Number.isFinite(cy)) return null;
  // Keep the click target stable under the hover marker and within its own day.
  const spacing = points.length > 1 ? Math.abs(points[1].x - points[0].x) : 24;
  const width = Math.min(24, spacing);
  return <g transform={`translate(${cx},${cy})`}>
    {onInspect && <rect x={-width / 2} y={-12} width={width} height={24} fill="transparent" cursor="pointer"
      onClick={(event) => onInspect(payload.date, event)} />}
    {spacing >= 9 && <circle className="recharts-area-dot" r={3.25} fill="var(--surface)"
      stroke={color} strokeWidth={1.6} pointerEvents="none" />}
  </g>;
}

export default function History({ monthlyRows, dailyRows, hasRecords, onInspect, allowCurve = false }) {
  const [metric, setMetric] = useState('tonnage');
  const [preferCurve, setPreferCurve] = useState(true);
  const gradient = useId();
  const [granularity, setGranularity] = useState(dailyRows?.length && dailyRows.length <= 62 ? 'day' : 'month');
  const byDay = granularity === 'day' && Array.isArray(dailyRows);
  const rows = byDay ? dailyRows : monthlyRows;
  const canSwitch = allowCurve && hasRecords && rows.length > 1;
  const showCurve = canSwitch && preferCurve;
  const Chart = showCurve ? AreaChart : BarChart;
  const color = metric === 'tonnage' ? '#426d81' : '#347668';
  const timeLabel = byDay ? 'ngày' : 'tháng';
  const hasMetricValues = rows.some((row) => isNumber(row[metric]));
  const dateLabel = (date, compact = false) => {
    const parts = date.split('-').reverse();
    return compact && byDay ? parts.slice(0, 2).join('/') : parts.join('/');
  };
  return (
    <article className="panel history-panel">
      <div className="panel-heading">
        <div><h3>Sản lượng theo {timeLabel}</h3><p>Chỉ tính các ngày nằm trong kỳ báo cáo</p></div>
        <div className="segmented" role="group" aria-label="Đơn vị biểu đồ">
          {Object.entries(metricNames).map(([key, label]) => <button key={key} type="button" aria-pressed={metric === key} onClick={() => setMetric(key)}>{label}</button>)}
        </div>
      </div>
      {Array.isArray(dailyRows) && <div className="history-controls"><div className="segmented" role="group" aria-label="Độ chi tiết thời gian">
        <button type="button" aria-pressed={byDay} onClick={() => setGranularity('day')}>Theo ngày</button>
        <button type="button" aria-pressed={!byDay} onClick={() => setGranularity('month')}>Theo tháng</button>
      </div>
        {canSwitch && <div className="segmented chart-type" role="group" aria-label="Loại biểu đồ">
          <button type="button" aria-pressed={showCurve} aria-label="Biểu đồ đường" title="Biểu đồ đường" onClick={() => setPreferCurve(true)}><ChartLine size={16} aria-hidden="true" /></button>
          <button type="button" aria-pressed={!showCurve} aria-label="Biểu đồ cột" title="Biểu đồ cột" onClick={() => setPreferCurve(false)}><ChartColumn size={16} aria-hidden="true" /></button>
        </div>}
        <span>{byDay ? 'Ngày không có bản ghi theo bộ lọc hiển thị bằng 0' : 'Tháng đầu / cuối có thể chưa đủ tháng'}</span></div>}
      {!hasRecords || !rows.length ? <div className="empty-panel"><p>Không có phát sinh trong kỳ đã chọn.</p></div> : <>
        <div className="history-unit">{metricNames[metric]}</div>
        {!hasMetricValues ? <div className="empty-panel"><p>Chưa đủ dữ liệu để tính {metricNames[metric]} trong kỳ đã chọn.</p></div> : <div className="history-chart" role="img" aria-label={`Biểu đồ sản lượng theo ${timeLabel}, đơn vị ${metricNames[metric]}. Số liệu chi tiết trong bảng bên dưới.`}>
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <Chart data={rows} margin={{ top: 10, right: showCurve ? 24 : 10, bottom: 0, left: 0 }} accessibilityLayer>
              <CartesianGrid strokeDasharray="2 5" vertical={false} stroke="var(--border-color)" />
              <XAxis dataKey="date" tickFormatter={(date) => dateLabel(date, true)} axisLine={false} tickLine={false} minTickGap={22} tick={{ fill: 'var(--text-muted)', fontSize: 12 }} dy={9} />
              <YAxis axisLine={false} tickLine={false} width={68} tick={{ fill: 'var(--text-muted)', fontSize: 12 }} tickFormatter={(value) => formatNumber(value)} />
              <Tooltip cursor={{ fill: 'var(--surface-muted)' }} formatter={(value) => [formatNumber(value), metricNames[metric]]} labelFormatter={(value) => `${byDay ? 'Ngày' : 'Tháng'} ${dateLabel(value)}`} contentStyle={{ background: 'var(--surface)', borderColor: 'var(--border-color)', borderRadius: 8, padding: '10px 14px', fontSize: 13, color: 'var(--text-main)', boxShadow: '0 6px 20px #2d3d4312' }} labelStyle={{ color: 'var(--text-main)', fontWeight: 600 }} itemStyle={{ color: 'var(--text-main)' }} />
              {showCurve ? <>
                <defs><linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={color} stopOpacity={0.32} />
                  <stop offset="100%" stopColor={color} stopOpacity={0.02} />
                </linearGradient></defs>
                <Area type="linear" dataKey={metric} stroke={color} strokeWidth={2.5}
                  fill={`url(#${gradient})`} fillOpacity={1} connectNulls={false} isAnimationActive={false}
                  dot={<HistoryPoint color={color} onInspect={byDay ? onInspect : undefined} />}
                  activeDot={{ r: 5, fill: color, stroke: 'var(--surface)', strokeWidth: 1.6, pointerEvents: 'none' }} />
              </> : <Bar dataKey={metric} fill={allowCurve ? color : metric === 'tonnage' ? '#64877b' : '#8094a0'} radius={[3, 3, 0, 0]} maxBarSize={48} isAnimationActive={false} cursor={byDay && onInspect ? 'pointer' : undefined} onClick={byDay && onInspect ? (row, _index, event) => onInspect(row.date || row.payload?.date, event) : undefined} />}
            </Chart>
          </ResponsiveContainer>
        </div>}
        <details className="chart-data"><summary>Xem bảng số liệu theo {timeLabel}</summary><div className="table-scroll" role="region" aria-label={`Bảng số liệu theo ${timeLabel}, có thể cuộn ngang`} tabIndex={0}><table><caption className="sr-only">Sản lượng theo {timeLabel} trong kỳ báo cáo</caption><thead><tr><th scope="col">{byDay ? 'Ngày' : 'Tháng'}</th><th scope="col">Tấn</th><th scope="col">TEU</th></tr></thead><tbody>{rows.map((row) => <tr key={row.date}><th scope="row">{byDay && onInspect ? <button className="inspect-label" type="button" onClick={(event) => onInspect(row.date, event)}>{dateLabel(row.date)}</button> : dateLabel(row.date)}</th><td>{formatNumber(row.tonnage)}</td><td>{formatNumber(row.teu)}</td></tr>)}</tbody></table></div></details>
      </>}
    </article>
  );
}
