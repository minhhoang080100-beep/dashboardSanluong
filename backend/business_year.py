"""Controlled revisions of past Bravo years. Never change an earlier source file."""
import json
import logging
import re

if __package__:
    from . import business_refresh as refresh, business_specs as specs
    from .business_data import report_path, load_report, parse_report, report_digest
    from .business_files import report_lock, save, RefreshError
    from .control_store import ControlError, _iso, require_scope
else:
    import business_refresh as refresh, business_specs as specs
    from business_data import report_path, load_report, parse_report, report_digest
    from business_files import report_lock, save, RefreshError
    from control_store import ControlError, _iso, require_scope


def _history(db, year):
    return db.execute("""SELECT * FROM business_year_events WHERE year=? ORDER BY id DESC LIMIT 20""",
                      (year,)).fetchall()


def _state(events, admin=False):
    latest = events[0] if events else None
    state = dict(revision=latest["id"] if latest else 0, open=bool(latest and latest["action"] != "close"),
                 can_manage=admin and refresh._history_enabled(report_path()))
    if admin:
        state["history"] = [dict(id=e["id"], action=e["action"], by=e["actor_name"], at=_iso(e["created_at"]),
                                 reason=e["reason"], docs=e["docs"], lines=e["lines"],
                                 changed=e["source_id"] != e["report_id"]) for e in events]
    return state


def _file(path, year, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ControlError(503, "BUSINESS_ARCHIVE_INVALID", "Cần kiểm tra khóa bản lưu.")
    return path.with_name(f"{path.stem}.{year}.{key}.revision.json")


def _payload(report):
    return {key: value for key, value in report.items() if key != "report_id"}


def _read(event):
    path = _file(report_path(), event["year"], event["file_key"])
    if not path.is_symlink():
        report = load_report(path)
        if (report["year"] == event["year"] and report["report_id"] == event["report_id"]
                and report_digest(_payload(report)) == event["file_key"]):
            return report
    raise ControlError(503, "BUSINESS_ARCHIVE_INVALID", "Cần kiểm tra nội dung bản lưu.")


def get(store, year, active_year, *, admin=False, allow_read=False):
    if year >= active_year:
        raise ControlError(404, "BUSINESS_YEAR_MISSING", "Năm này chưa có bản lưu.")
    with store._db() as db:
        events = _history(db, year)
    data = (_read(events[0]) if events else
            refresh.historical_report(year, active_year, allow_read=allow_read))
    return data, _state(events, admin)


def _changed():
    raise ControlError(409, "BUSINESS_ARCHIVE_CHANGED", "Bản lưu hoặc quy cách đã thay đổi. Hãy tải lại báo cáo.")


def require_open(store, year, revision, key):
    if year is None or revision is None or year >= load_report()["year"]:
        _changed()
    if not refresh._history_enabled(report_path()):
        raise ControlError(409, "BUSINESS_HISTORY_DISABLED", "Chưa bật kết nối Bravo cho các năm trước.")
    with store._db() as db:
        events = _history(db, year)
    if not events or events[0]["id"] != revision or events[0]["report_id"] != key:
        _changed()
    if not _state(events)["open"]:
        raise ControlError(409, "BUSINESS_ARCHIVE_CLOSED", "Năm đã khóa. Liên hệ quản trị viên để mở lại.")
    return _read(events[0])


def _fresh(previous, now):
    year = previous["year"]
    data = refresh.read_prior_year(year, now)
    # As for the active year, confirm cancelled lines with a second consistent read.
    if any(new["posted"][k] < old["posted"][k] for old, new in
           zip(previous["months"], data["months"]) for k in ("docs", "lines")):
        if refresh.read_prior_year(year, now) != data:
            raise ControlError(409, "BUSINESS_ARCHIVE_UNSTABLE", "Hai lần đọc Bravo khác nhau. Hãy thử lại.")
    parse_report(json.dumps(data, allow_nan=False, ensure_ascii=False).encode())
    return dict(data, report_id=report_digest({k: data[k] for k in ("year", "labels", "months", "spec_index")}))


def _preserve(path, report):
    # Publish only by inserting the event below. A failed transaction can at
    # most leave an unreferenced file, never a changed published aggregate.
    data = _payload(report)
    key = report_digest(data)
    file = _file(path, report["year"], key)
    if file.is_symlink():
        raise ControlError(503, "BUSINESS_ARCHIVE_INVALID", "Đường dẫn bản lưu không hợp lệ.")
    if not file.exists():
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        parse_report(payload.encode("utf-8"))
        save(file, payload, replace=False)
    if load_report(file) != report:
        raise ControlError(503, "BUSINESS_ARCHIVE_INVALID", "Không xác minh được bản lưu.")
    return key


def change(store, user, body):
    action, year, reason = body.action, body.year, body.reason.strip()
    if not reason or not reason.isprintable():
        raise ControlError(422, "BUSINESS_YEAR_REASON", "Ghi rõ căn cứ thao tác trong một dòng.")
    path = report_path()
    now = refresh.datetime.now(refresh.VIETNAM)
    if year >= now.year or year >= load_report()["year"]:
        raise ControlError(409, "BUSINESS_YEAR_ACTIVE", "Chỉ áp dụng cho các năm trước năm đang đồng bộ.")
    if not refresh._history_enabled(path):
        raise ControlError(409, "BUSINESS_HISTORY_DISABLED", "Chưa bật kết nối Bravo cho các năm trước.")
    try:
        with report_lock(path):
            previous, state = get(store, year, load_report()["year"])
            if (state["revision"] != body.revision or previous["report_id"] != body.report_id
                    or (action == "reopen" and state["open"])
                    or (action == "refresh" and not state["open"])
                    or (action == "close" and state["revision"] and not state["open"])):
                _changed()
            current = previous
            if action != "reopen":
                current = _fresh(previous, now)
                if action == "close" and current["report_id"] != body.report_id:
                    raise ControlError(409, "BUSINESS_YEAR_LATE_INVOICES",
                                       "Bravo có thay đổi. Hãy cập nhật hóa đơn và kiểm tra lại trước khi chốt.")
            key = _preserve(path, current)
            with store._db(write=True) as db:
                actor = store._actor(db, user, admin=True)
                require_scope(actor, "all")
                if (_state(_history(db, year))["revision"] != body.revision
                        or specs._revision(specs._latest(db, year)) != body.spec_revision):
                    _changed()
                values = [sum(m["posted"][k] for m in current["months"]) for k in ("docs", "lines")]
                db.execute("""INSERT INTO business_year_events
                    (year,action,reason,actor_id,actor_name,created_at,source_id,report_id,file_key,spec_revision,docs,lines)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (year, action, reason, actor["id"], actor["display_name"], store.clock(),
                            body.report_id, current["report_id"], key, body.spec_revision, *values))
                return _state(_history(db, year), admin=True)
    except ControlError:
        raise
    except RefreshError:
        raise ControlError(409, "BUSINESS_REPORT_BUSY", "Đang cập nhật Bravo. Vui lòng thử lại sau.") from None
    except Exception as exc:
        logging.getLogger(__name__).warning("Bravo archive update failed (%s)", type(exc).__name__)
        raise ControlError(503, "BUSINESS_ARCHIVE_UNAVAILABLE",
                           "Chưa thể cập nhật năm. Bản lưu trước vẫn được giữ nguyên.") from None
