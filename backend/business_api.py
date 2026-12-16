"""Internal, authenticated views of the business office report."""
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import Field

if __package__:
    from . import business_adjustments as adjustments
    from .business_data import load_report, report_digest
    from .business_refresh import dashboard_report, refresh_if_due
    from .business_export import export_report
    from .control_store import ControlError, require_admin, require_scope
    from .control_api import InputModel, business_reader, get_store, require_user
else:
    import business_adjustments as adjustments
    from business_data import load_report, report_digest
    from business_refresh import dashboard_report, refresh_if_due
    from business_export import export_report
    from control_store import ControlError, require_admin, require_scope
    from control_api import InputModel, business_reader, get_store, require_user

router = APIRouter(prefix="/api/business", tags=["Kinh doanh"])


class ReportInput(InputModel):
    report_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class Proposal(ReportInput):
    month: int = Field(strict=True, ge=1, le=12)
    category: str = Field(pattern=r"^[0-9]{3}$")
    net: int = Field(strict=True, ge=-(10**12), le=10**12)
    vat: int = Field(strict=True, ge=-(10**12), le=10**12)
    reason: str = Field(min_length=1, max_length=1000)
    reference: str = Field(min_length=1, max_length=255)


class Decision(ReportInput):
    decision: Literal["approved", "rejected", "cancelled"]
    note: str = Field(default="", max_length=1000)


def _reader(user=Depends(require_user)):
    require_scope(user, "all")
    if user.get("role") != "admin" and not business_reader(user):
        raise ControlError(403, "BUSINESS_FORBIDDEN", "Tài khoản chưa được cấp quyền xem báo cáo Kinh doanh.")
    return user


def _manager(user=Depends(require_user)):
    require_admin(user)
    require_scope(user, "all")
    return user


def _current(report_id):
    report = dashboard_report(load_report())
    if report["report_id"] != report_id:
        raise ControlError(409, "BUSINESS_REPORT_CHANGED",
                           "Dữ liệu nguồn đã thay đổi. Tải lại báo cáo trước khi tiếp tục.")
    return report


def _month_keys(report):
    # A new December invoice must not invalidate a reviewed January proposal.
    # Revalidate it if the posted amounts or population for January change.
    return {m["month"]: report_digest([report["year"], m["month"], report["labels"],
                                      {k: m["posted"][k] for k in ("docs", "lines", "byCode")}])
            for m in report["months"]}


@router.get("/report")
def business_report(user=Depends(_reader), store=Depends(get_store)):
    try:
        base = load_report()
    except ControlError as exc:
        if exc.code != "BUSINESS_REPORT_MISSING":
            raise
        base = None
    data, refresh_status = refresh_if_due(base)
    if data is None:
        if refresh_status:
            raise ControlError(503, "BUSINESS_REPORT_UNAVAILABLE",
                               "Chưa tải được dữ liệu từ Bravo. Vui lòng thử lại sau ít phút.")
        raise ControlError(503, "BUSINESS_REPORT_MISSING", "Chưa có dữ liệu báo cáo kinh doanh.")
    report = dashboard_report(data)
    key = report["report_id"]
    manage = user["role"] == "admin"
    scope = tuple(_month_keys(report).values())
    changes = ([dict(item, report_id=key) for item in adjustments.list_adjustments(store, user, scope)] if manage
               else [dict(item, status="approved") for item in adjustments.approved_amounts(store, scope)])
    return {"report": report, "can_manage": manage, "adjustments": changes,
            "refresh_status": refresh_status}


@router.get("/export")
def export_business(report_id: str = Query(pattern=r"^[a-f0-9]{64}$"),
                    mode: Literal["posted", "issued"] = "posted",
                    month: int = Query(default=0, ge=0, le=12), user=Depends(_reader)):
    """Export exactly the source data being viewed, without a second SQL read."""
    report = _current(report_id)
    if month and month not in {m["month"] for m in report["months"]}:
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Chưa có số liệu tháng đã chọn.")
    filename = f'Bravo-{report["year"]}-{month:02d}-{mode}.xlsx' if month else f'Bravo-{report["year"]}-{mode}.xlsx'
    return Response(export_report(report, mode, month),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


@router.post("/adjustments", status_code=201)
def propose(body: Proposal, user=Depends(_manager), store=Depends(get_store)):
    report = _current(body.report_id)
    if (body.month not in {m["month"] for m in report["months"]}
            or body.category not in report["labels"]):
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Kỳ hoặc khoản mục không có trong báo cáo.")
    item = adjustments.create_adjustment(store, user, _month_keys(report)[body.month],
                                         **body.model_dump(exclude={"report_id"}))
    return dict(item, report_id=body.report_id)


@router.post("/adjustments/{adjustment_id}/decision")
def decide(body: Decision, adjustment_id: int = Path(ge=1, le=2**63-1),
           user=Depends(_manager), store=Depends(get_store)):
    report = _current(body.report_id)
    item = adjustments.decide_adjustment(store, user, tuple(_month_keys(report).values()), adjustment_id,
                                         decision=body.decision, note=body.note)
    return dict(item, report_id=body.report_id)
