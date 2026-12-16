import { ArrowUpRight, ChevronDown, KeyRound, LogOut, UserRound } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { readOnlyPreview } from '../preview/preview-mode';

export default function SidebarAccount({ user, logout, changePassword, busy, tools, currentHref, onNavigate }) {
  const account = useRef(null);
  const roleLabel = { admin: 'Quản trị viên', manager: 'Quản lý', viewer: 'Người xem' }[user.role] || 'Tài khoản nội bộ';
  const Avatar = tools.find(({ href }) => href === currentHref)?.icon || UserRound;
  useEffect(() => {
    const closeOutside = (event) => {
      if (!account.current?.contains(event.target)) account.current?.removeAttribute('open');
    };
    const closeOnEscape = (event) => {
      if (event.key === 'Escape' && account.current?.open) {
        account.current.open = false;
        account.current.querySelector('summary')?.focus();
      }
    };
    document.addEventListener('pointerdown', closeOutside);
    document.addEventListener('focusin', closeOutside);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('pointerdown', closeOutside);
      document.removeEventListener('focusin', closeOutside);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, []);
  const closeMenu = () => {
    account.current.open = false;
    account.current.querySelector('summary')?.focus();
  };
  return (
    <details className="sidebar-account" ref={account}>
      <summary aria-label={`Tài khoản: ${user.display_name}`}>
        <span className="sidebar-avatar"><Avatar size={20} aria-hidden="true" /></span>
        <span className="sidebar-account-name"><small>{readOnlyPreview ? 'Bản xem thử · Chỉ đọc' : roleLabel}</small><strong>{user.display_name}</strong></span>
        <ChevronDown size={14} aria-hidden="true" />
      </summary>
      <div className="sidebar-account-menu user-tools">
        <div className="sidebar-account-info"><strong>{user.display_name}</strong><span>{roleLabel}</span></div>
        {readOnlyPreview && <div className="account-preview-note">Bản xem thử · Chỉ đọc</div>}
        {tools.length > 0 && <nav aria-label="Công cụ quản trị">
          {tools.map(({ href, label, icon: Icon }) => (
            <a key={href} className="button" href={href} aria-disabled={busy || undefined}
              aria-current={currentHref === href ? 'page' : undefined}
              onClick={(event) => { onNavigate(event); if (!busy) closeMenu(); }}>
              <Icon size={16} aria-hidden="true" />{label}
            </a>
          ))}
        </nav>}
        <a className="button" href="/classic.html" aria-disabled={busy || undefined}
          onClick={(event) => { if (busy) event.preventDefault(); }}><ArrowUpRight size={16} aria-hidden="true" />Giao diện cũ</a>
        <button className="button" type="button" disabled={busy} onClick={() => { closeMenu(); changePassword(); }}><KeyRound size={16} aria-hidden="true" />Đổi mật khẩu</button>
        <button className="button" type="button" onClick={() => { closeMenu(); logout(); }}><LogOut size={16} aria-hidden="true" />Đăng xuất</button>
      </div>
    </details>
  );
}
