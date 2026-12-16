"""Refresh just the unpaired months on an authenticated dashboard read.

The Excel reference, its related diagnostics and all adjustment inputs are
immutable here. A complete local import advances the comparison period.
"""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time

if __package__:
    from .business_data import TIME_FORMAT, load_report, parse_report, report_path
    from .business_files import RefreshError, report_lock, save
    from .bravo.model import CATEGORIES, pending_months
    from .bravo.reconcile import reconcile
    from .bravo.source import read_sales
else:
    from business_data import TIME_FORMAT, load_report, parse_report, report_path
    from business_files import RefreshError, report_lock, save
    from bravo.model import CATEGORIES, pending_months
    from bravo.reconcile import reconcile
    from bravo.source import read_sales


VIETNAM = timezone(timedelta(hours=7))
_log = logging.getLogger(__name__)
_retry_after = {}


def _read_pending(base, now):
    start = len(base["months"]) + 1
    last = now.month
    if base["labels"] != CATEGORIES:
        raise ValueError("Danh mục chưa khớp bản đối chiếu.")
    rows = read_sales(base["year"], last, first_month=start, unattended=True,
                      trust_certificate=os.getenv("BRAVO_TRUST_CERTIFICATE") == "1",
                      timeout_seconds=18)
    recent = pending_months(rows, base["year"], start, last)
    previous = base.get("provisional", [])
    if len(recent) < len(previous) or any(
        new["posted"][name] < old["posted"][name]
        for old, new in zip(previous, recent) for name in ("docs", "lines")
    ):
        raise ValueError("Số chứng từ hoặc dòng tạm tính giảm.")
    reconcile(rows, None, {"months": [], "provisional": recent})
    candidate = {k: v for k, v in base.items() if k != "report_id"}
    candidate.update(provisional=recent, provisionalAsOf=now.strftime(TIME_FORMAT))
    text = json.dumps(candidate, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    parse_report(text.encode("utf-8"))
    return text


def _due(base, now, interval):
    previous = datetime.strptime(base.get("provisionalAsOf", base["asOf"]), TIME_FORMAT)
    return now >= previous.replace(tzinfo=VIETNAM) + timedelta(minutes=interval)


def refresh_if_due(base):
    """Return the last good data and a status code, never SQL errors or credentials."""
    value = os.getenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "").strip()
    if not value or value == "0":
        return base, None
    now = datetime.now(VIETNAM)
    path = report_path()
    try:
        interval = int(value)
        if not 5 <= interval <= 1440 or path.suffix.lower() != ".json" or path.is_symlink():
            raise ValueError("Cấu hình cập nhật không đúng.")
        if base["year"] != now.year:
            return base, "year"
        if len(base["months"]) >= now.month:
            return base, "closed"
        if not _due(base, now, interval):
            return base, "current"
        if time.monotonic() < _retry_after.get(path, 0):
            return base, "failed"
        with report_lock(path):
            current = load_report()
            if current != base:
                return current, "reloaded"
            payload = _read_pending(current, now)
            latest = load_report()
            if latest != current:
                return latest, "reloaded"
            save(path, payload)
            _retry_after.pop(path, None)
            return load_report(), "updated"
    except RefreshError:
        return base, "busy"
    except Exception as exc:
        _retry_after[path] = time.monotonic() + 60
        _log.warning("Bravo refresh failed (%s), retaining prior snapshot", type(exc).__name__)
        return base, "failed"
