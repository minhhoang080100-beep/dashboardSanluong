"""Refresh the Vietnam calendar year straight from posted Bravo invoices."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time

if __package__:
    from .business_data import TIME_FORMAT, load_report, parse_report, report_digest, report_path
    from .business_specs import build_index
    from .business_files import RefreshError, report_lock, save
    from .bravo.model import ACCOUNTS, CATEGORIES, pending_months
    from .bravo.reconcile import reconcile
    from .bravo.source import document_key, read_sales
    from .control_store import ControlError
else:
    from business_data import TIME_FORMAT, load_report, parse_report, report_digest, report_path
    from business_specs import build_index
    from business_files import RefreshError, report_lock, save
    from bravo.model import ACCOUNTS, CATEGORIES, pending_months
    from bravo.reconcile import reconcile
    from bravo.source import document_key, read_sales
    from control_store import ControlError


VIETNAM = timezone(timedelta(hours=7))
_log = logging.getLogger(__name__)
_retry_after = {}


def _bravo_stats(stats):
    # A legacy file may have allocated Cửa Lò revenue to C5 by a workbook
    # amount match. Undo that split. Only native invoice fields leave the API.
    by_code = {}
    for code, units in stats["byCode"].items():
        parts = units.copy()
        if "c5" in parts:
            extra = parts.pop("c5")
            parts["cl"] = [a + b for a, b in zip(parts.get("cl", [0, 0]), extra)]
        by_code[code] = parts
    fields = ("docs", "lines", "net", "vat", "tonQty", "unknown", "unmapped", "adjustments",
              "nonzero", "mapped", "repeatTons", "repeatCont", "taxMismatch")
    result = {k: stats[k] for k in fields} | {"byCode": by_code, "audit": {"goods": stats["audit"]["goods"]}}
    if "invoiceStatuses" in stats:
        result.update(invoiceStatuses=stats["invoiceStatuses"], vatDelta=stats["vatDelta"],
                      vatOnly=stats["audit"]["vatOnly"], vatOnlyCount=stats["audit"]["vatOnlyCount"])
    if "cargoReview" in stats:
        result["cargoReview"] = stats["cargoReview"]
    return result


def _aggregate(year, as_of, months, labels):
    return dict(source="bravo", year=year, asOf=as_of, labels=labels,
                months=[dict(month=m["month"], posted=_bravo_stats(m["posted"]),
                             issued=_bravo_stats(m["issued"])) for m in months])


def dashboard_report(report):
    """Use only the invoice section of a legacy file, also during SQL outages."""
    if report.get("source") == "bravo":
        return report
    current = _aggregate(report["year"], report.get("provisionalAsOf", report["asOf"]),
                         report["months"] + report.get("provisional", []), report["labels"])
    current["report_id"] = report_digest({k: current[k] for k in ("year", "labels", "months")})
    return current


def _existing():
    try:
        return load_report()
    except ControlError as exc:
        if exc.code == "BUSINESS_REPORT_MISSING":
            return None
        raise


def _aggregate_sales(rows, year, first, last, as_of):
    months = pending_months(rows, year, first, last)
    if not months:
        return None
    reconcile(rows, None, {"months": months})
    return _aggregate(year, as_of, months, CATEGORIES)


def _trust_bravo_certificate():
    # Require both the temporary opt-in and the Railway deployment markers.
    return os.getenv("BRAVO_TRUST_CERTIFICATE") == "1" and all(
        os.getenv(key, "").strip() for key in ("RAILWAY_SERVICE_ID", "RAILWAY_DEPLOYMENT_ID"))


def _read_year(now):
    rows = read_sales(now.year, now.month, first_month=1, unattended=True,
                      trust_certificate=_trust_bravo_certificate(),
                      timeout_seconds=18)
    result = _aggregate_sales(rows, now.year, 1, now.month, now.strftime(TIME_FORMAT))
    if result:
        result["spec_index"] = build_index(rows)
    return result


def can_lookup_invoices(report):
    return _current_format(report) and all(
        os.getenv(key, "").strip() for key in ("BRAVO_SERVER", "BRAVO_USER", "BRAVO_PASSWORD"))


def read_invoice_period(report, month, *, document_number="", document_serial=""):
    """Verify the requested period against the exact report without writing a new snapshot."""
    selected = [m for m in report["months"] if not month or m["month"] == month]
    if not selected:
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Chưa có số liệu tháng đã chọn.")
    if not can_lookup_invoices(report):
        raise ControlError(503, "INVOICE_LOOKUP_DISABLED", "Tra cứu từng dòng cần kết nối trực tiếp với Bravo.")
    first, last = selected[0]["month"], selected[-1]["month"]
    lookup = {}
    if document_number != "" or document_serial != "":
        document = document_key(document_number, document_serial)
        if document is None:
            raise ControlError(422, "INVALID_DOCUMENT_FILTER", "Cần số chứng từ và ký hiệu hợp lệ.")
        lookup["document"] = document
    rows = read_sales(report["year"], last, first_month=first, unattended=True,
                      trust_certificate=_trust_bravo_certificate(), timeout_seconds=18, **lookup)
    current = _aggregate_sales(rows, report["year"], first, last, report["asOf"])
    if not current or current["labels"] != report["labels"] or current["months"] != selected:
        raise ControlError(409, "BUSINESS_REPORT_CHANGED",
                           "Số tổng hợp và chi tiết Bravo chưa khớp. Vui lòng cập nhật báo cáo.")
    # Check the entire period before narrowing to complete matching documents.
    if lookup:
        rows = [row for row in rows if row.document_match]
        if len({row.doc for row in rows if (row.account or "").strip() in ACCOUNTS}) > 1:
            raise ControlError(409, "AMBIGUOUS_DOCUMENT",
                               "Có nhiều chứng từ trùng số và ký hiệu. Hãy chọn đúng tháng để tra cứu.")
    return rows


def _candidate(base, now):
    candidate = _read_year(now)
    if candidate is None:
        if base and base["year"] < now.year:
            return None
        raise ValueError("Bravo chưa trả chứng từ.")
    if base and base["year"] == now.year:
        previous = base["months"] + base.get("provisional", [])
        if len(candidate["months"]) < len(previous):
            raise ValueError("Thiếu kỳ đã có chứng từ.")
        # Posted invoices can be cancelled. Require a second consistent read
        # of every month before accepting lower counts, never a missing month.
        if any(new["posted"][key] < old["posted"][key]
               for old, new in zip(previous, candidate["months"]) for key in ("docs", "lines")):
            if _read_year(now) != candidate:
                raise ValueError("Hai lần đọc Bravo cho kết quả khác nhau.")
    payload = json.dumps(candidate, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    parse_report(payload.encode("utf-8"))
    return payload


def _current_format(data):
    return data.get("source") == "bravo" and all(
        "invoiceStatuses" in row["posted"] and "cargoReview" in row["posted"] for row in data["months"])


def refresh_if_due(base):
    """Return a complete aggregate or the previous one and a safe failure status."""
    value = os.getenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "").strip()
    if not value or value == "0":
        return base, None
    now = datetime.now(VIETNAM)
    path = report_path()
    try:
        interval = int(value)
        if not 5 <= interval <= 1440 or path.suffix.lower() != ".json" or path.is_symlink():
            raise ValueError("Cấu hình cập nhật không đúng.")
        if base and base["year"] > now.year:
            return base, "failed"
        if base and base["year"] == now.year and _current_format(base) and "spec_index" in base:
            last = datetime.strptime(base["asOf"], TIME_FORMAT).replace(tzinfo=VIETNAM)
            if last <= now < last + timedelta(minutes=interval):
                return base, "current"
        retry, status = _retry_after.get(path, (0, None))
        if time.monotonic() < retry:
            return base, status
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with report_lock(path):
            current = _existing()
            if current != base:
                return current or base, "reloaded" if current else "failed"
            payload = _candidate(current, now)
            if payload is None:
                _retry_after[path] = (time.monotonic() + interval * 60, "year")
                return base, "year"
            latest = _existing()
            if latest != current:
                return latest or base, "reloaded" if latest else "failed"
            # Preserve the pre-migration snapshot for rollback and the last
            # snapshot of the previous year. Never overwrite an existing archive.
            if current and (not _current_format(current) or current["year"] != now.year):
                archive = path.with_name(f"{path.stem}.{current['year']}.{current['report_id']}.json")
                if not archive.exists() and not archive.is_symlink():
                    save(archive, path.read_text(encoding="utf-8-sig"))
            save(path, payload)
            _retry_after.pop(path, None)
            return load_report(), "updated"
    except RefreshError:
        return base, "busy"
    except Exception as exc:
        _retry_after[path] = (time.monotonic() + 60, "failed")
        _log.warning("Bravo refresh failed (%s), retaining prior aggregate", type(exc).__name__)
        return base, "failed"
