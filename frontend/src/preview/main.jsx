import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowUpRight, LayoutGrid } from 'lucide-react';
import '../index.css';
import App from '../App.jsx';
import SoftWorkspace from './SoftWorkspace';
import SoftDock from './SoftDock';
import './soft-ui-preview.css';
import './soft-ui-navigation.css';
import './soft-ui-report.css';
import './soft-select.css';
import './soft-dock.css';

// Separate Vite entry: reuse application behavior while trying presentation changes.
export function SoftUiPreview() {
  return (
    <div className="soft-preview">
      <div className="soft-preview-toolbar">
        <div className="soft-preview-heading">
          <LayoutGrid size={19} aria-hidden="true" />
          <div><strong>Cảng Nghệ Tĩnh</strong>
          <span className="soft-preview-badge">Bản xem thử · Chỉ đọc</span></div>
        </div>
        <a className="soft-preview-original" href="/" aria-label="Giao diện hiện tại" title="Giao diện hiện tại">
          <span>Giao diện hiện tại</span> <ArrowUpRight size={17} aria-hidden="true" />
        </a>
      </div>
      <App navigationVariant="sidebar" Dock={SoftDock} Workspace={SoftWorkspace} />
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <StrictMode><SoftUiPreview /></StrictMode>,
);
