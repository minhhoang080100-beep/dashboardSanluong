import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowUpRight, LayoutGrid } from 'lucide-react';
import '../index.css';
import App from '../App.jsx';
import SoftWorkspace from './SoftWorkspace';
import SoftDock from './SoftDock';
import { readOnlyPreview } from './preview-mode';
import './soft-ui-preview.css';
import './soft-ui-navigation.css';
import './soft-ui-report.css';
import './soft-tools.css';
import './soft-select.css';
import './soft-dock.css';
import './executive.css';

export function SoftDashboard() {
  return (
    <div className="soft-preview">
      <div className="soft-preview-toolbar">
        <div className="soft-preview-heading">
          <LayoutGrid size={19} aria-hidden="true" />
          <div><strong>Cảng Nghệ Tĩnh</strong>
          <span className="soft-preview-badge">{readOnlyPreview ? 'Bản xem thử · Chỉ đọc' : 'Điều hành sản xuất'}</span></div>
        </div>
        <a className="soft-preview-original" href="/classic.html" aria-label="Giao diện cũ" title="Giao diện cũ">
          <span>Giao diện cũ</span> <ArrowUpRight size={17} aria-hidden="true" />
        </a>
      </div>
      <App navigationVariant="sidebar" Dock={SoftDock} Workspace={SoftWorkspace} />
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <StrictMode><SoftDashboard /></StrictMode>,
);
