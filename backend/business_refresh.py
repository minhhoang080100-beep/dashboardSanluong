"""Refresh the Vietnam calendar year straight from posted Bravo invoices."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
import time

if __package__:
    from .business_data import TIME_FORMAT, load_report, parse_report, report_digest, report_path
    from .business_specs import build_index, confirmation_ready
    from .business_files import RefreshError, report_lock, save
    from .bravo.model import ACCOUNTS, CATEGORIES, pending_months
    from .bravo.reconcile import reconcile
    from .bravo.source import document_key, read_sales
    from .control_store import ControlError
else:
    from business_data import TIME_FORMAT, load_report, parse_report, report_digest, report_path
    from business_specs import build_index, confirmation_ready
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


def request_refresh(report_id):
    """Expire only the active version whose detail no longer agrees with the totals."""
    path = report_path()
    try:
        if _history_enabled(path):
            current = _existing()
            if current and dashboard_report(current)["report_id"] == report_id:
                save(path.with_suffix(".stale"), report_id)
    except (ControlError, OSError):
        _log.warning("Could not expire mismatched Bravo snapshot")


def _stale(path, base):
    marker = path.with_suffix(".stale")
    if marker.is_symlink():
        return False
    try:
        with marker.open("rb") as stream:
            return stream.read(65) == base["report_id"].encode("ascii")
    except FileNotFoundError:
        return False


def next_refresh(report):
    """Next eligible source check. An idle service can run it later."""
    try:
        minutes = int(os.getenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "0"))
        if 5 <= minutes <= 1440 and "asOf" in report:
            last = datetime.strptime(report["asOf"], TIME_FORMAT).replace(tzinfo=VIETNAM)
            return (last + timedelta(minutes=minutes)).isoformat()
    except (TypeError, ValueError):
        pass
    return None


def read_invoice_period(report, month, *, document_number="", document_serial="", spec_details=False):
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
    if spec_details:
        lookup["spec_details"] = True
    rows = read_sales(report["year"], last, first_month=first, unattended=True,
                      trust_certificate=_trust_bravo_certificate(), timeout_seconds=18, **lookup)
    current = _aggregate_sales(rows, report["year"], first, last, report["asOf"])
    if not current or current["labels"] != report["labels"] or current["months"] != selected:
        raise ControlError(409, "BUSINESS_REPORT_CHANGED",
                           "Số tổng hợp và chi tiết Bravo chưa khớp. Vui lòng cập nhật báo cáo.")
    # Check the entire period before narrowing to complete matching documents.
    if "document" in lookup:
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
        if base and base["year"] == now.year and _current_format(base) and confirmation_ready(base):
            last = datetime.strptime(base["asOf"], TIME_FORMAT).replace(tzinfo=VIETNAM)
            if last <= now < last + timedelta(minutes=interval) and not _stale(path, base):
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
                if archive.is_symlink():
                    raise ValueError("Bản lưu năm không hợp lệ.")
                if archive.exists():
                    if load_report(archive)["report_id"] != current["report_id"]:
                        raise ValueError("Mã bản lưu không khớp với dữ liệu.")
                else:
                    save(archive, path.read_text(encoding="utf-8-sig"), replace=False)
            save(path, payload)
            try:
                path.with_suffix(".stale").unlink(missing_ok=True)
            except OSError:
                _log.warning("Could not clear Bravo refresh marker")
            _retry_after.pop(path, None)
            return load_report(), "updated"
    except RefreshError:
        return base, "busy"
    except Exception as exc:
        _retry_after[path] = (time.monotonic() + 60, "failed")
        _log.warning("Bravo refresh failed (%s), retaining prior aggregate", type(exc).__name__)
        return base, "failed"


def _archives(path):
    # Only names written by our year rollover / migration, never a user path.
    pattern = re.compile(re.escape(path.stem) + r"\.([0-9]{4})\.([0-9a-f]{64})(?:\.full)?\.json")
    if path.parent.is_dir():
        for item in path.parent.iterdir():
            match = pattern.fullmatch(item.name)
            if match and not item.is_symlink() and item.is_file():
                yield int(match[1]), match[2], item


def _archived_report(path, year):
    candidates = []
    for saved_year, key, file in _archives(path):
        if saved_year != year:
            continue
        data = load_report(file)
        if data["year"] != year or data["report_id"] != key:
            raise ControlError(503, "BUSINESS_ARCHIVE_INVALID", "Cần kiểm tra lại bản lưu năm đã chọn.")
        candidates.append(dashboard_report(data))
    if not candidates:
        return None
    return max(candidates, key=lambda r: (datetime.strptime(r["asOf"], TIME_FORMAT),
                                          len(r["months"]), "spec_index" in r, r["report_id"]))


def _history_enabled(path):
    interval = os.getenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "").strip()
    return (interval.isdecimal() and len(interval) <= 4 and 5 <= int(interval) <= 1440
            and path.suffix.lower() == ".json" and not path.is_symlink()
            and all(os.getenv(key, "").strip() for key in ("BRAVO_SERVER", "BRAVO_USER", "BRAVO_PASSWORD")))


def history_options(active_year):
    path = report_path()
    years = {active_year}
    try:
        years.update(year for year, _, _ in _archives(path) if 1900 <= year < active_year)
    except OSError:
        _log.warning("Cannot enumerate prior Bravo years")
    return dict(active_year=active_year, available_years=sorted(years, reverse=True),
                can_read_history=_history_enabled(path))


def partial_archive(report):
    # The last sync may have run before the final December invoice was posted.
    return len(report["months"]) < 12 or datetime.strptime(report["asOf"], TIME_FORMAT).year <= report["year"]


def read_prior_year(year, now):
    rows = read_sales(year, 12, first_month=1, unattended=True,
                      trust_certificate=_trust_bravo_certificate(), timeout_seconds=18)
    data = _aggregate_sales(rows, year, 1, 12, now.strftime(TIME_FORMAT))
    if not data:
        raise ControlError(404, "BUSINESS_YEAR_MISSING", f"Chưa có dữ liệu Bravo năm {year}.")
    if len(data["months"]) != 12:
        raise ControlError(409, "BUSINESS_YEAR_INCOMPLETE",
                           f"Bravo chưa có đủ 12 tháng năm {year}. Chưa lưu báo cáo năm.")
    data["spec_index"] = build_index(rows)
    return data


def historical_report(year, active_year, *, allow_read=False):
    """Read an immutable aggregate. Never refresh, replace or downgrade the active year."""
    path = report_path()
    now = datetime.now(VIETNAM)
    missing = ControlError(404, "BUSINESS_YEAR_MISSING", f"Chưa có dữ liệu Bravo năm {year}.")
    if not 1900 <= year < active_year or year >= now.year:
        raise missing
    saved = None
    try:
        saved = _archived_report(path, year)
        if saved and not partial_archive(saved):
            return saved
        if not allow_read or not _history_enabled(path):
            if saved:
                return saved
            raise missing
        with report_lock(path):
            saved = _archived_report(path, year)
            if saved and not partial_archive(saved):
                return saved
            data = read_prior_year(year, now)
            if saved and any(new["posted"][k] < old["posted"][k]
                             for old, new in zip(saved["months"], data["months"]) for k in ("docs", "lines")):
                # Keep a longer prior snapshot visible until the source reduction is verified.
                return saved
            payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            parse_report(payload.encode("utf-8"))
            key = report_digest({k: data[k] for k in ("year", "labels", "months", "spec_index")})
            # The data key excludes asOf. A final read may have the same content
            # as an earlier December archive. Preserve both timestamps.
            archive = path.with_name(f"{path.stem}.{year}.{key}.full.json")
            if archive.exists() or archive.is_symlink():
                raise RefreshError("Archive already exists")
            save(archive, payload, replace=False)
            return load_report(archive)
    except ControlError:
        if saved:
            return saved
        raise
    except RefreshError:
        if saved:
            return saved
        raise ControlError(409, "BUSINESS_REPORT_BUSY", "Đang cập nhật Bravo. Vui lòng thử lại sau.") from None
    except Exception as exc:
        _log.warning("Bravo archive unavailable (%s)", type(exc).__name__)
        if saved:
            return saved
        raise ControlError(503, "BUSINESS_ARCHIVE_UNAVAILABLE",
                           f"Chưa đọc được đầy đủ dữ liệu Bravo năm {year}. Vui lòng thử lại.") from None
