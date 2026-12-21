import { useCallback, useEffect, useRef, useState } from 'react';
import { apiRequest } from './api-client';
import { readOnlyPreview, savedThrough } from './preview/preview-mode';

export function usePlanAlerts(user) {
  const enabled = !readOnlyPreview && !savedThrough && Object.hasOwn(user, 'alert_role');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [panel, setPanel] = useState(null);
  const pending = useRef(null);
  const writing = useRef(false);
  const reload = useCallback(async () => {
    if (!enabled || pending.current || writing.current) return;
    const controller = new AbortController();
    pending.current = controller;
    try {
      const result = await apiRequest('/plan-alerts', { signal: controller.signal });
      if (pending.current === controller) {
        setData(result);
        setError('');
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }, [enabled]);
  useEffect(() => {
    if (!enabled) return;
    reload();
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [enabled, reload]);
  useEffect(() => {
    if (!enabled) return;
    const timer = setInterval(reload, data?.checking && !error ? 2500 : 60000);
    window.addEventListener('focus', reload);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', reload);
    };
  }, [enabled, data?.checking, error, reload]);

  const onAction = useCallback(async (action, payload) => {
    if (!enabled || writing.current) throw new Error('Đang cập nhật cảnh báo. Vui lòng thử lại.');
    writing.current = true;
    setBusy(true);
    pending.current?.abort();
    pending.current = null;
    try {
      const result = await apiRequest('/plan-alerts/' + action, { method: 'POST', body: payload });
      setData(result);
      setError('');
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }, [enabled]);
  return {
    enabled,
    trigger: { data, error, onOpen: (id) => { setPanel({ id }); reload(); } },
    center: panel && { data, error, busy, initialId: panel.id, onClose: () => setPanel(null), onReload: reload, onAction },
  };
}
