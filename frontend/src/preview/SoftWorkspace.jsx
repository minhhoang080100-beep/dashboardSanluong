import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { LayoutGrid, Menu, X } from 'lucide-react';
import ReportSearch from './ReportSearch';

// Draw the shell as one surface. Keeping corner radii in px prevents them
// from stretching when the viewport or mobile address bar changes size.
function surfacePath(w, h, search, mobile) {
  const y = mobile ? 52 : 53;
  const r = Math.min(32, (h - y) / 2);
  const simple = mobile || w < 840;
  const left = simple ? Math.max(112, w - 160) : Math.min(224, w * .24);
  const peak = left + (simple ? 40 : 56);
  const middle = Math.round(w * .522);
  const cutout = search && !simple ?
    `H${middle - 153} c28 0 22 62 49 62 h208 c27 0 21 -62 49 -62` : '';
  return `M1 ${y + r} Q1 ${y} ${r + 1} ${y} H${left}
    C${left + 25} ${y} ${peak - 26} 1 ${peak} 1 ${cutout}
    H${w - r - 1} Q${w - 1} 1 ${w - 1} ${r + 1}
    V${h - r - 1} Q${w - 1} ${h - 1} ${w - r - 1} ${h - 1}
    H${r + 1} Q1 ${h - 1} 1 ${h - r - 1} Z`;
}

function ShellSurface({ search }) {
  const svg = useRef(null);
  const rim = useId();
  useLayoutEffect(() => {
    const node = svg.current;
    const mobile = window.matchMedia('(max-width:760px), (max-height:420px)');
    const draw = () => {
      const { width, height } = node.getBoundingClientRect();
      node.querySelector('path').setAttribute('d', surfacePath(width, height, search, mobile.matches));
    };
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(node);
    mobile.addEventListener('change', draw);
    return () => { observer.disconnect(); mobile.removeEventListener('change', draw); };
  }, [search]);
  return <>
    <svg ref={svg} aria-hidden="true" className="workspace-surface">
      <defs><linearGradient id={rim} x1="0%" y1="15%" x2="90%" y2="85%">
        <stop stopColor="#fff" /><stop offset=".47" stopColor="#edf0ed"/><stop offset="1" stopColor="#bdc9c2" />
      </linearGradient></defs>
      <path fill="var(--soft-base)" stroke={`url(#${rim})`} strokeWidth="1.5" />
    </svg>
    <svg className="workspace-curve" width="23" height="124" aria-hidden="true">
      <path d="M 19 0 C 19 31 6 35 6 62 S 19 93 19 124 H 23 V 0" fill="var(--soft-base)" />
      <path d="M 19 0 C 19 31 6 35 6 62 S 19 93 19 124" fill="none" stroke="#ffffffcf" strokeWidth="1.5" />
    </svg>
    {search && <svg className="panel-curve" width="20" height="124" aria-hidden="true">
      <path d="M16 0 C16 32 6 40 6 62 S16 92 16 124 H20 V0" fill="var(--surface-muted)" />
      <path d="M16 0 C16 32 6 40 6 62 S16 92 16 124" stroke="#bcc9c1" strokeWidth="5" fill="none" />
    </svg>}
  </>;
}

function ReportMenu({ panelRef }) {
  const [open, setOpen] = useState(false);
  const menu = useRef(null);
  const toggle = useRef(null);
  useEffect(() => {
    if (!open) return;
    const closeOutside = (event) => {
      if (!menu.current.contains(event.target) && !toggle.current.contains(event.target)) setOpen(false);
    };
    const escape = (event) => {
      if (event.key === 'Escape') { setOpen(false); toggle.current.focus(); }
    };
    const close = () => setOpen(false);
    window.addEventListener('hashchange', close);
    document.addEventListener('pointerdown', closeOutside);
    document.addEventListener('focusin', closeOutside);
    document.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('hashchange', close);
      document.removeEventListener('pointerdown', closeOutside);
      document.removeEventListener('focusin', closeOutside);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);

  return <>
    <button type="button" className="workspace-toggle" ref={toggle} aria-label="Danh mục báo cáo"
      aria-expanded={open} aria-controls="report-menu" onClick={() => setOpen(!open)}>
      {open ? <X size={19} /> : <Menu size={19} />}
    </button>
    <aside className="report-menu" ref={menu} id="report-menu" aria-label="Tùy chọn báo cáo" data-open={open}>
      <div ref={panelRef} className="report-controls" />
    </aside>
  </>;
}

export default function SoftWorkspace({ activeView, panelRef, searchRef, children }) {
  const report = activeView === 'reports';
  return <div className="soft-workspace" data-view={activeView}>
    <ShellSurface search={report} />
    <div className="workspace-heading"><LayoutGrid size={17} aria-hidden="true" />
      <span>Cảng Nghệ Tĩnh</span>
    </div>
    {report && <>
      <ReportSearch searchRef={searchRef} />
      <ReportMenu panelRef={panelRef} />
    </>}
    {children}
  </div>;
}
