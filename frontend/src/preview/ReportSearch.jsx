import { Search } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import './report-search.css';

const sections = [
  ['overview', 'Tổng quan điều hành'],
  ['cargo', 'Mặt hàng và hướng hàng'],
  ['production', 'Phân tích sản lượng'],
  ['voyages', 'Chuyến tàu'],
  ['customers', 'Khách hàng'],
  ['data-quality', 'Nguồn dữ liệu & định nghĩa'],
];

function normalize(text) {
  return text.trim().toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd');
}

function findMatches(value, report) {
  const query = normalize(value);
  const items = sections.filter(([, label]) => normalize(label).includes(query))
    .map(([id, label]) => ({ id, label }));
  if (query && report) {
    for (const item of report.items) {
      if (!normalize(item.label).includes(query)) continue;
      items.push({ ...item, reportId: report.reportId });
      if (items.length >= 8) break;
    }
  }
  return items;
}

export default function ReportSearch({ searchRef }) {
  const input = useRef(null);
  const listId = useId();
  const [query, setQuery] = useState('');
  const [items, setItems] = useState(null);
  const [index, setIndex] = useState(0);
  const active = items?.[index];
  const search = (value) => {
    setQuery(value);
    setItems(findMatches(value, searchRef.current));
    setIndex(0);
  };
  useEffect(() => {
    const shortcut = (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k' || document.querySelector('dialog[open]')) return;
      event.preventDefault();
      input.current.focus();
      input.current.select();
    };
    document.addEventListener('keydown', shortcut);
    return () => document.removeEventListener('keydown', shortcut);
  }, []);

  function select({ id, label, reportId, selection }) {
    const main = document.getElementById('main-content');
    const target = id && document.getElementById(id);
    const report = searchRef.current;
    if (selection && report?.reportId !== reportId) return search(query);
    setQuery('');
    input.current.blur();
    if (selection) {
      report.open({ selection, label, trigger: input.current });
      return;
    }
    if (id && window.location.hash !== '#'+id) {
      window.location.hash = id;
      main.focus({preventScroll:true});
      return;
    }
    if (!target) {main.scrollTop=0;return;}
    if (id === 'data-quality') target.open = true;
    if (id === 'overview') main.scrollTop = 0;
    else target.scrollIntoView({ block: 'start' });
    (target.querySelector('summary') || main).focus({ preventScroll: true });
  }

  function navigate(event) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'Escape') {
      setQuery('');
      input.current.blur();
    } else if (event.key === 'Enter' && active) {
      event.preventDefault();
      select(active);
    } else if (items?.length && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
      event.preventDefault();
      const next = (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      setIndex(next);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' });
    }
  }

  return <div className="report-search" role="search">
    <div className="report-search-field">
      <Search size={17} aria-hidden="true" />
      <input ref={input} role="combobox" autoComplete="off" aria-autocomplete="list"
        aria-label="Tìm trong báo cáo" placeholder="Tìm kiếm" aria-keyshortcuts="Control+k Meta+k"
        aria-expanded={items !== null} aria-controls={listId}
        aria-activedescendant={active ? `${listId}-${index}` : undefined}
        value={query} onChange={(event) => search(event.target.value)}
        onFocus={() => search(query)} onBlur={() => setItems(null)} onKeyDown={navigate} />
      {!query && <kbd aria-hidden="true">{/Mac/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'}</kbd>}
    </div>
    <div className="report-search-results" hidden={!items}>
      <div role="listbox" aria-label="Kết quả tìm kiếm" id={listId}>
        {items?.map((item, i) => <div id={`${listId}-${i}`} key={i} role="option" aria-selected={i === index}
          onMouseDown={(event) => event.preventDefault()} onClick={() => select(item)}>
          {item.label}{item.group && <small>{item.group}</small>}
        </div>)}
      </div>
      {!items?.length && <p role="status">Không tìm thấy mục phù hợp.</p>}
    </div>
  </div>;
}
