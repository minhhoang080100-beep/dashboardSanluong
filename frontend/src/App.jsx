import { BarChart3, Braces, BriefcaseBusiness, ClipboardList, LayoutGrid, Settings } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import Dashboard from './components/Dashboard';
import Auth from './components/Auth';
import SidebarAccount from './components/SidebarAccount';
import { AlertBell, AlertCenter, AlertOverview } from './components/PlanAlerts';
import { usePlanAlerts } from './usePlanAlerts';
import portLogo from './assets/nghetinh-port-logo.png';
import { permittedHash, primaryRoute } from './app-navigation';
import { savedThrough } from './preview/preview-mode';
import './App.css';

const ApiInspector = lazy(() => import('./components/ApiInspector'));
const Business = lazy(() => import('./components/Business'));
const businessSection = { href: '#business', label: 'Kinh doanh', icon: BriefcaseBusiness };

const plans = { href: '#management', label: 'Kế hoạch', icon: ClipboardList };
const headerSections = [{ href: '#overview', label: 'Báo cáo sản lượng', icon: BarChart3 }, plans];
const sidebarSections = [
  { href: '#overview', label: 'Tổng quan', icon: LayoutGrid },
  { href: '#production', label: 'Khai thác', icon: BarChart3 },
];
const systemSections = [
  { href: '#api-inspector', label: 'Kiểm tra API', icon: Braces },
  { href: '#admin', label: 'Quản trị', icon: Settings },
];

function AppShell({ user, logout, changePassword, navigationVariant, Dock, Workspace }) {
  const sidebar = navigationVariant === 'sidebar';
  const alerts = usePlanAlerts(user);
  const bell = alerts.enabled && <AlertBell {...alerts.trigger} />;
  const shell = useRef(null);
  const header = useRef(null);
  const main = useRef(null);
  const searchRef = useRef(null);
  const [reportPanel, setReportPanel] = useState(null);
  const [hash, setHash] = useState(() => permittedHash(window.location.hash, user));
  const [businessSelection, setBusinessSelection] = useState(null);
  function openBusiness(selection) {
    if (planBusy || permittedHash('#business', user) !== '#business') return;
    setBusinessSelection(selection);
    window.location.hash = '#business';
  }
  const [planBusy, setPlanBusy] = useState(false);
  const [tooltipsHidden, setTooltipsHidden] = useState(false);
  const activeView = hash === '#management' ? 'management' : hash === '#admin' ? 'admin'
    : hash === '#api-inspector' ? 'api-inspector' : hash === '#business' ? 'business' : 'reports';
  const tools = systemSections.filter(({ href }) => permittedHash(href, user) === href);
  const sections = [...(sidebar ? sidebarSections : headerSections)];
  if (permittedHash('#business', user) === '#business') sections.push(businessSection);
  if (sidebar) {
    sections.push(plans);
    if (tools.length) sections.push({ href: '#admin', label: 'Hệ thống', icon: Settings });
  } else sections.push(...tools);
  const currentHref = sidebar ? primaryRoute(hash) : activeView === 'reports' ? '#overview' : hash;
  useEffect(() => {
    const element = header.current;
    if (!element) return;
    const measure = () => shell.current?.style.setProperty('--header-height', `${element.getBoundingClientRect().height}px`);
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const handleHash = () => {
      if (planBusy) { window.history.replaceState(null, '', hash); return; }
      const next = permittedHash(window.location.hash, user);
      if (window.location.hash && window.location.hash !== next) window.history.replaceState(null, '', next);
      if (next !== '#business') setBusinessSelection(null);
      setHash(next);
    };
    handleHash();
    window.addEventListener('hashchange', handleHash);
    return () => window.removeEventListener('hashchange', handleHash);
  }, [user, planBusy, hash]);
  useEffect(() => {
    if (!planBusy) return;
    const warnBeforeLeaving = (event) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warnBeforeLeaving);
    return () => window.removeEventListener('beforeunload', warnBeforeLeaving);
  }, [planBusy]);
  const scrollToTop = useCallback(() => {
    (Workspace ? main.current : window)?.scrollTo({ top: 0, behavior: 'instant' });
  }, [Workspace]);
  useEffect(() => {
    if (!sidebar && !['#overview', '#management', '#admin', '#api-inspector', '#business'].includes(hash)) return;
    const frame = requestAnimationFrame(scrollToTop);
    return () => cancelAnimationFrame(frame);
  }, [hash, scrollToTop, sidebar]);

  function navigate(event) {
    if (planBusy) { event.preventDefault(); return; }
    const href = event.currentTarget.hash;
    if (window.location.hash !== href || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    // A repeated click does not fire hashchange, even after scrolling away.
    event.preventDefault();
    if (!sidebar && activeView === 'reports' && href !== '#overview') {
      document.getElementById(href.slice(1))?.scrollIntoView({ block: 'start' });
    } else scrollToTop();
  }

  const content = (
    <main ref={main} className="main-content" id="main-content" tabIndex={-1}>
      {savedThrough && <div className="saved-source" role="note">Bản thử · SmartTOS đến {savedThrough.split('-').reverse().join('/')} (chưa chốt) · Bravo dùng bản lưu</div>}
      {sidebar && tools.length > 1 && currentHref === '#admin' &&
        <nav className="section-switch system-switch" aria-label="Hệ thống">
          {tools.slice().reverse().map(({ href, icon: Icon, label }) =>
            <a href={href} key={href} aria-disabled={planBusy || undefined} onClick={navigate}
              aria-current={hash === href ? 'page' : undefined}><Icon size={16} aria-hidden="true" />{label}</a>)}
        </nav>}
      {activeView === 'business'
        ? <Suspense fallback={<div className="view-loading" role="status">Đang tải báo cáo Kinh doanh…</div>}>
          <Business user={user} onBusy={setPlanBusy} initialSelection={businessSelection} />
        </Suspense>
        : activeView === 'api-inspector'
        ? <Suspense fallback={<div className="view-loading" role="status">Đang tải mục kiểm tra API…</div>}><ApiInspector /></Suspense>
        : <Dashboard user={user} activeView={activeView} anchor={hash} onPlanBusyChange={setPlanBusy} compactLayout={sidebar} reportPanel={reportPanel} searchRef={searchRef} onBusiness={openBusiness}
            alertOverview={alerts.enabled && <AlertOverview {...alerts.trigger} />} />}
    </main>
  );
  return (
    <div ref={shell} className="app-shell">
      <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus(); }}>Đến nội dung chính</a>
      <header ref={header} className="top-header">
        <div className="header-content">
          {sidebar && Dock && <Dock currentHref={currentHref} />}
          {!sidebar && <a className="brand" href="#overview" aria-label="Cảng Nghệ Tĩnh — Báo cáo sản lượng" aria-disabled={planBusy || undefined} onClick={(event) => { if (planBusy) event.preventDefault(); }}>
            <img className="brand-logo" src={portLogo} width="918" height="577" alt="NgheTinhPort – Cảng Nghệ Tĩnh" />
          </a>}
          <nav className="top-nav" aria-label="Điều hướng chính"
            data-tooltips-hidden={sidebar && tooltipsHidden || undefined}
            onKeyDown={sidebar ? (event) => { if (event.key === 'Escape') setTooltipsHidden(true); } : undefined}
            onFocusCapture={sidebar ? () => setTooltipsHidden(false) : undefined}
            onPointerOver={sidebar ? () => setTooltipsHidden(false) : undefined}>
            {sections.map(({ href, label, icon: Icon }) => (
              <a className="nav-item" href={href} key={href} aria-current={currentHref === href ? 'page' : undefined} aria-disabled={planBusy || undefined} onClick={navigate}>
                {sidebar ? <span className="sidebar-nav-icon"><Icon size={18} aria-hidden="true" /></span> : <Icon size={17} aria-hidden="true" />}
                <span className={sidebar ? 'sidebar-nav-text' : undefined}>{label}</span>
              </a>
            ))}
          </nav>
          {!sidebar && <div className="user-tools">{bell}<span title={user.display_name}>{user.display_name}</span><button className="button" type="button" disabled={planBusy} onClick={changePassword}>Đổi mật khẩu</button><button className="button" type="button" onClick={logout}>Đăng xuất</button></div>}
        </div>
      </header>
      {sidebar && bell}
      {alerts.center && <AlertCenter {...alerts.center} />}
      {sidebar && <SidebarAccount user={user} logout={logout} changePassword={changePassword} busy={planBusy}
        tools={tools} currentHref={hash} onNavigate={navigate} />}
      {Workspace ? <Workspace activeView={activeView} panelRef={setReportPanel} searchRef={searchRef}>{content}</Workspace> : content}
    </div>
  );
}

function App({ navigationVariant = 'header', Dock, Workspace }) {
  return <Auth>{({ user, logout, changePassword }) => <AppShell key={user.id} user={user} logout={logout} changePassword={changePassword} navigationVariant={navigationVariant} Dock={Dock} Workspace={Workspace} />}</Auth>;
}

export default App;
