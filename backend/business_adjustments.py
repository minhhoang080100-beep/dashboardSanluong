"""Append-only proposals and decisions in the dashboard control database.

The caller binds report_id to the verified source and period. These functions
never edit invoices or report data. A proposal with no decision is pending.
"""
if __package__:
    from .control_store import ControlError, ControlStore, _iso, require_scope
else:
    from control_store import ControlError, ControlStore, _iso, require_scope


CATEGORIES = frozenset({"001", "002", "003", "004", "005", "007", "008", "009", "010", "012"})
_SELECT = """
    SELECT a.id, a.report_id, a.month, a.category, a.net, a.vat, a.reason, a.reference,
           a.created_by, a.created_by_name, a.created_at, COALESCE(d.status,'pending') AS status,
           d.reviewed_by, d.reviewed_by_name, d.reviewed_at, COALESCE(d.note,'') AS note
    FROM business_adjustments a LEFT JOIN business_decisions d ON d.adjustment_id=a.id
    WHERE a.report_id IN ({keys})
"""


def _validate_report_id(report_id):
    if (not isinstance(report_id, str) or not 1 <= len(report_id) <= 128
            or report_id != report_id.strip() or "\0" in report_id):
        raise ControlError(422, "INVALID_BUSINESS_REPORT", "Mã báo cáo không hợp lệ.")


def _actor(store, db, user, report_id):
    actor = require_scope(store._actor(db, user, admin=True), "all")
    _keys(report_id)
    return actor


def _keys(scope):
    keys = scope if isinstance(scope, tuple) else (scope,)
    if not 1 <= len(keys) <= 12:
        raise ControlError(422, "INVALID_BUSINESS_REPORT", "Kỳ báo cáo không hợp lệ.")
    for key in keys:
        _validate_report_id(key)
    return keys


def _select(scope):
    keys = _keys(scope)
    return _SELECT.format(keys=",".join("?" for _ in keys)), keys


def _text(value, label, *, limit=1000, required=True):
    if (not isinstance(value, str) or "\0" in value or len(value) > limit
            or (required and not value.strip())):
        raise ControlError(422, "INVALID_ADJUSTMENT", f"{label} không hợp lệ (tối đa {limit} ký tự).")
    return value.strip()


def _view(row):
    result = dict(row)
    result["created_at"] = _iso(row["created_at"])
    if row["reviewed_at"] is not None:
        result["reviewed_at"] = _iso(row["reviewed_at"])
    return result


def _get(db, report_id, adjustment_id):
    query, keys = _select(report_id)
    row = db.execute(query + " AND a.id=?", (*keys, adjustment_id)).fetchone()
    if row is None:
        raise ControlError(404, "ADJUSTMENT_NOT_FOUND", "Không tìm thấy đề xuất trong báo cáo.")
    return _view(row)


def list_adjustments(store: ControlStore, user: dict, report_id: str) -> list[dict]:
    with store._db() as db:
        db.execute("BEGIN")
        _actor(store, db, user, report_id)
        query, keys = _select(report_id)
        return [_view(r) for r in db.execute(query + " ORDER BY a.id DESC", keys)]


def approved_amounts(store: ControlStore, report_id: str) -> list[dict]:
    """Internal projection for an already authorized report. No review or identity data."""
    keys = _keys(report_id)
    placeholders = ",".join("?" for _ in keys)
    with store._db() as db:
        return [dict(row) for row in db.execute(f"""
            SELECT a.month,a.category,a.net,a.vat
            FROM business_adjustments a JOIN business_decisions d ON d.adjustment_id=a.id
            WHERE a.report_id IN ({placeholders}) AND d.status='approved' ORDER BY a.id
        """, keys)]


def create_adjustment(store: ControlStore, user: dict, report_id: str, *, month: int, category: str,
                      net: int, vat: int, reason: str, reference: str) -> dict:
    _validate_report_id(report_id)
    with store._db(write=True) as db:
        actor = _actor(store, db, user, report_id)
        if type(month) is not int or not 1 <= month <= 12:
            raise ControlError(422, "INVALID_ADJUSTMENT", "Tháng điều chỉnh không hợp lệ.")
        if not isinstance(category, str) or category not in CATEGORIES:
            raise ControlError(422, "INVALID_ADJUSTMENT", "Mã khoản mục không hợp lệ.")
        if any(type(v) is not int or abs(v) > 10**12 for v in (net, vat)) or net == vat == 0:
            raise ControlError(422, "INVALID_ADJUSTMENT", "Cần điều chỉnh ít nhất một khoản, tối đa 1.000 tỷ đồng mỗi khoản.")
        reason = _text(reason, "Lý do")
        reference = _text(reference, "Chứng từ đối chiếu", limit=255)
        cursor = db.execute("""
            INSERT INTO business_adjustments(
                report_id,month,category,net,vat,reason,reference,created_by,created_by_name,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (report_id, month, category, net, vat, reason, reference,
              actor["id"], actor["display_name"], store.clock()))
        return _get(db, report_id, cursor.lastrowid)


def decide_adjustment(store: ControlStore, user: dict, report_id: str, adjustment_id: int, *,
                      decision: str, note: str) -> dict:
    # BEGIN IMMEDIATE serializes the pending check and decision. The decision
    # primary key also enforces one final outcome per proposal.
    with store._db(write=True) as db:
        actor = _actor(store, db, user, report_id)
        if type(adjustment_id) is not int or not 1 <= adjustment_id < 2**63:
            raise ControlError(422, "INVALID_ADJUSTMENT", "Mã đề xuất không hợp lệ.")
        if decision not in ("approved", "rejected", "cancelled"):
            raise ControlError(422, "INVALID_ADJUSTMENT", "Quyết định không hợp lệ.")
        note = _text(note, "Ghi chú", required=decision == "rejected")
        proposal = _get(db, report_id, adjustment_id)
        if proposal["status"] != "pending":
            raise ControlError(409, "ADJUSTMENT_CLOSED", "Đề xuất đã được xử lý.")
        owner = proposal["created_by"] == actor["id"]
        if owner and decision != "cancelled":
            raise ControlError(403, "ADJUSTMENT_SELF_REVIEW", "Người tạo không được tự duyệt hoặc từ chối đề xuất.")
        if not owner and decision == "cancelled":
            raise ControlError(403, "ADJUSTMENT_NOT_OWNER", "Chỉ người tạo được hủy đề xuất.")
        db.execute("""
            INSERT INTO business_decisions(adjustment_id,status,reviewed_by,reviewed_by_name,reviewed_at,note)
            VALUES(?,?,?,?,?,?)
        """, (adjustment_id, decision, actor["id"], actor["display_name"], store.clock(), note))
        return _get(db, report_id, adjustment_id)
