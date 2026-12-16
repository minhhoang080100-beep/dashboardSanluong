"""Internal, authenticated views of the business office report."""
from typing import Literal

from fastapi import APIRouter, Depends, Path
from pydantic import Field

if __package__:
    from . import business_adjustments as adjustments
    from .business_data import load_report
    from .business_refresh import refresh_if_due
    from .control_store import ControlError, require_admin, require_scope
    from .control_api import InputModel, business_reader, get_store, require_user
else:
    import business_adjustments as adjustments
    from business_data import load_report
    from business_refresh import refresh_if_due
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
    report = load_report()
    if report["report_id"] != report_id:
        raise ControlError(409, "BUSINESS_REPORT_CHANGED",
                           "Dữ liệu nguồn đã thay đổi. Tải lại báo cáo trước khi tiếp tục.")
    return report


@router.get("/report")
def business_report(user=Depends(_reader), store=Depends(get_store)):
    report, refresh_status = refresh_if_due(load_report())
    key = report["report_id"]
    manage = user["role"] == "admin"
    changes = (adjustments.list_adjustments(store, user, key) if manage
               else [dict(item, status="approved") for item in adjustments.approved_amounts(store, key)])
    return {"report": report, "can_manage": manage, "adjustments": changes,
            "refresh_status": refresh_status}


@router.post("/adjustments", status_code=201)
def propose(body: Proposal, user=Depends(_manager), store=Depends(get_store)):
    report = _current(body.report_id)
    if (body.month not in {m["month"] for m in report["months"]}
            or body.category not in report["labels"]):
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Kỳ hoặc khoản mục không có trong báo cáo.")
    return adjustments.create_adjustment(store, user, body.report_id, **body.model_dump(exclude={"report_id"}))


@router.post("/adjustments/{adjustment_id}/decision")
def decide(body: Decision, adjustment_id: int = Path(ge=1, le=2**63-1),
           user=Depends(_manager), store=Depends(get_store)):
    _current(body.report_id)
    return adjustments.decide_adjustment(store, user, body.report_id, adjustment_id,
                                         decision=body.decision, note=body.note)
