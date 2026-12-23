"""Internal, authenticated views of the business office report."""
from hashlib import sha256
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field, model_validator

if __package__:
    from . import business_specs as specs, business_year as archive, business_refresh as refresh
    from . import business_adjustments as adjustments
    from .business_data import load_report, report_digest
    from .business_refresh import (dashboard_report, refresh_if_due, can_lookup_invoices,
                                   read_invoice_period, history_options, partial_archive)
    from .bravo.invoices import matching_lines, review_group
    from .bravo.source import document_key
    from .business_export import export_report, quarter_available
    from .business_goods import goods_catalog
    from .control_store import ControlError, require_admin, require_scope
    from .control_api import InputModel, business_reader, get_store, require_user
else:
    import business_specs as specs, business_year as archive, business_refresh as refresh
    import business_adjustments as adjustments
    from business_data import load_report, report_digest
    from business_refresh import (dashboard_report, refresh_if_due, can_lookup_invoices,
                                  read_invoice_period, history_options, partial_archive)
    from bravo.invoices import matching_lines, review_group
    from bravo.source import document_key
    from business_export import export_report, quarter_available
    from business_goods import goods_catalog
    from control_store import ControlError, require_admin, require_scope
    from control_api import InputModel, business_reader, get_store, require_user

router = APIRouter(prefix="/api/business", tags=["Kinh doanh"])
_lookup_slot = BoundedSemaphore(1)
_PAGE_SIZE = 20


class ReportInput(InputModel):
    report_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class InvoiceSearch(ReportInput):
    month: int = Field(default=0, strict=True, ge=0, le=12)
    mode: Literal["posted", "issued"] = "posted"
    number: str = Field(default="", max_length=50, pattern=r"^[A-Za-z0-9._/-]*$")
    document_number: str = Field(default="", strict=True, max_length=20, pattern=r"^[0-9]*$", repr=False)
    document_serial: str = Field(default="", strict=True, max_length=20, pattern=r"^[A-Za-z0-9._/-]*$", repr=False)
    classification: Literal["all", "unknown", "direct", "inferred", "alias", "service"] = "all"
    review_group: Literal["all", "unmatched", "ambiguous", "adjustment", "values", "vat_only", "zero", "other"] = "all"
    service_ids: list[Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]] = Field(
        default_factory=list, min_length=1, max_length=20)
    line_ref: str | None = Field(default=None, strict=True, pattern=r"^[0-9a-fA-F]{12}$", repr=False)
    page: int = Field(default=1, strict=True, ge=1, le=1_000_000)
    revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_document(self):
        if self.service_ids:
            self.service_ids = sorted(set(self.service_ids))
        if "line_ref" in self.model_fields_set:
            if not self.line_ref or self.number or self.model_fields_set.intersection({"document_number", "document_serial"}):
                raise ControlError(422, "INVALID_LINE_FILTER", "Tra mã dòng riêng với số hóa đơn hoặc chứng từ.")
            self.line_ref = self.line_ref.upper()
        if self.review_group != "all" and self.classification != "unknown":
            raise ControlError(422, "INVALID_REVIEW_GROUP", "Chỉ lọc lý do cho các dòng chưa xác định mặt hàng.")
        # An explicitly empty document search must never fall back to listing the whole period.
        if not self.model_fields_set.intersection({"document_number", "document_serial"}):
            return self
        if self.number:
            raise ControlError(422, "CONFLICTING_INVOICE_FILTERS",
                               "Chỉ tra cứu theo số hóa đơn hoặc số chứng từ trong một lần.")
        key = document_key(self.document_number, self.document_serial)
        if key is None:
            raise ControlError(422, "INVALID_DOCUMENT_FILTER",
                               "Nhập đủ số chứng từ nguyên dương và ký hiệu hợp lệ, tối đa 20 ký tự mỗi ô.")
        self.document_number, self.document_serial = key
        return self


class _InvoiceRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request):
            try:
                return await original(request)
            except RequestValidationError:
                # A missing report_id can cause FastAPI to echo the entire request body.
                raise ControlError(422, "INVALID_INVOICE_SEARCH", "Thông tin tra cứu không hợp lệ.") from None

        return handler


class YearChange(ReportInput):
    year: int = Field(strict=True, ge=1900, le=9999)
    action: Literal["reopen", "refresh", "close"]
    reason: str = Field(min_length=1, max_length=300, repr=False)
    revision: int = Field(strict=True, ge=0, le=2**63-1)
    spec_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class SpecPeriod(ReportInput):
    year: int | None = Field(default=None, strict=True, ge=1900, le=9999)
    archive_revision: int | None = Field(default=None, strict=True, ge=1, le=2**63-1)
    month: int = Field(default=0, strict=True, ge=0, le=12)
    mode: Literal["posted", "issued"] = "posted"


class SpecFilters(InputModel):
    queue: Literal["spec", "missing"] = "spec"
    review_group: Literal["all", "unmatched", "ambiguous", "adjustment", "values",
                          "vat_only", "zero", "other", "suggested"] = "all"
    service_ids: list[Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]] = Field(
        default_factory=list, max_length=20)
    line_ref: str = Field(default="", pattern=r"^(?:[a-fA-F0-9]{12})?$", repr=False)
    source: str = Field(default="", max_length=256)
    state: Literal["pending", "noted", "done", "all"] = "pending"
    number: str = Field(default="", max_length=50, pattern=r"^[A-Za-z0-9._/-]*$")
    page: int = Field(default=1, strict=True, ge=1, le=1_000_000)


    @model_validator(mode="after")
    def validate_queue(self):
        if ((self.queue == "missing" and self.source)
                or (self.queue == "spec" and (self.line_ref or self.service_ids or self.review_group != "all"))):
            raise ControlError(422, "INVALID_SPEC_FILTER", "Bộ lọc không phù hợp danh sách đã chọn.")
        return self


class SpecSearch(SpecPeriod, SpecFilters):
    spec_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class SpecLine(InputModel):
    key: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: int = Field(ge=0, strict=True)
    fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$", repr=False)


class SpecUpdate(SpecPeriod):
    selection: list[SpecLine] = Field(min_length=1, max_length=20)
    option: str = Field(min_length=1, max_length=32)
    note: str = Field(default="", max_length=300)
    view: SpecFilters | None = None


def _spec_editor(user=Depends(require_user)):
    return specs.require_editor(user)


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


def _current(report_id, year=None, store=None):
    report = dashboard_report(load_report())
    if year is not None and year != report["year"]:
        report, _ = archive.get(store, year, report["year"])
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
def business_report(year: int | None = Query(default=None, ge=1900, le=9999), user=Depends(_reader), store=Depends(get_store)):
    try:
        base = load_report()
    except ControlError as exc:
        if exc.code != "BUSINESS_REPORT_MISSING":
            raise
        base = None
    # Explicit past years must not trigger a refresh of the active year.
    data, refresh_status = ((base, None) if year is not None and base and year < base["year"]
                            else refresh_if_due(base))
    if data is None:
        if refresh_status:
            raise ControlError(503, "BUSINESS_REPORT_UNAVAILABLE",
                               "Chưa tải được dữ liệu từ Bravo. Vui lòng thử lại sau ít phút.")
        raise ControlError(503, "BUSINESS_REPORT_MISSING", "Chưa có dữ liệu báo cáo kinh doanh.")
    active_year = data["year"]
    historical = year is not None and year < active_year
    year_state = None
    if historical:
        data, year_state = archive.get(store, year, active_year, admin=user["role"] == "admin", allow_read=True)
        refresh_status = "archive"
    report = dashboard_report(data)
    if year is not None and year != report["year"]:
        raise ControlError(404, "BUSINESS_YEAR_MISSING", f"Chưa có dữ liệu Bravo năm {year}.")
    key = report["report_id"]
    manage = not historical and user["role"] == "admin"
    editable = not historical or (year_state["open"] and refresh._history_enabled(refresh.report_path()))
    scope = tuple(_month_keys(report).values())
    changes = ([dict(item, report_id=key) for item in adjustments.list_adjustments(store, user, scope)] if manage
               else [dict(item, status="approved") for item in adjustments.approved_amounts(store, scope)])
    public, revision = specs.project(store, report)
    return {"report": public, "can_manage": manage, "adjustments": changes,
            "can_edit_specs": editable and specs.editor(user), "spec_revision": revision,
            "spec_ready": editable and "spec_index" in report and can_lookup_invoices(report),
            "confirmation_ready": editable and specs.confirmation_ready(report) and can_lookup_invoices(report),
            "year_state": year_state, "refresh_due_at": None if historical else refresh.next_refresh(report),
            "goods_catalog": goods_catalog(report),
            "can_lookup_invoices": manage and can_lookup_invoices(report),
            "refresh_status": refresh_status, "historical": historical,
            "archive_incomplete": historical and partial_archive(report),
            **history_options(active_year)}


def change_year(body: YearChange, response: Response, user=Depends(_manager), store=Depends(get_store)):
    response.headers["Cache-Control"] = "no-store"
    return archive.change(store, user, body)


router.add_api_route("/archive", change_year, methods=["POST"], route_class_override=_InvoiceRoute)


def _invoice_page(body, rows):
    # Pin both the search and every displayed field, including other pages.
    # A changed invoice number need not change the monthly aggregate. Each
    # digest has a fixed length and only one page of details is retained.
    filters = body.model_dump(exclude={"revision", "page"})
    if not body.service_ids:
        filters.pop("service_ids")
    if not body.line_ref:
        filters.pop("line_ref")
    if body.review_group == "all":
        filters.pop("review_group")
    if not body.document_number:
        filters.pop("document_number")  # Keep revisions for existing invoice-only searches.
        filters.pop("document_serial")
    digest = sha256(report_digest(filters).encode("ascii"))
    start = (body.page - 1) * _PAGE_SIZE
    page = []
    total = 0
    review = {}
    found_ref = False
    for line in matching_lines(rows, mode=body.mode, number=body.number, classification=body.classification,
                               service_ids=body.service_ids):
        if body.line_ref:
            if line["line_ref"] != body.line_ref:
                continue
            if found_ref:
                raise ControlError(409, "AMBIGUOUS_LINE_REF", "Mã dòng trùng. Hãy tra cứu theo chứng từ.")
            found_ref = True
        # The summary covers all matching pages and groups. Any change to a
        # different group must also invalidate this page and its summary.
        digest.update(report_digest(line).encode("ascii"))
        if line["classification"] == "unknown":
            line["review_group"] = review_group(line)
        if body.classification == "unknown":
            group = line["review_group"]
            for key in ("all", group):
                bucket = review.setdefault(key, dict(lines=0, net=0, vat=0))
                bucket["lines"] += 1
                bucket["net"] += line["net"]
                bucket["vat"] += line["vat"]
            if body.review_group not in ("all", group):
                continue
        if start <= total < start + _PAGE_SIZE:
            page.append(line)
        total += 1
    revision = digest.hexdigest()
    if body.revision and revision != body.revision:
        raise ControlError(409, "INVOICE_DETAILS_CHANGED", "Chi tiết đã thay đổi. Vui lòng tra cứu lại.")
    result = dict(report_id=body.report_id, revision=revision, page=body.page,
                  pages=(total + _PAGE_SIZE - 1) // _PAGE_SIZE, total=total, lines=page)
    if body.classification == "unknown":
        result.update(review_group=body.review_group, review_summary=review)
    return result


def search_invoices(body: InvoiceSearch, response: Response, user=Depends(_manager)):
    """Use a request body so search identifiers never appear in URLs or access logs."""
    response.headers["Cache-Control"] = "no-store"
    if body.page > 1 and not body.revision:
        raise ControlError(422, "INVOICE_REVISION_REQUIRED", "Hãy tra cứu từ trang đầu.")
    if not _lookup_slot.acquire(blocking=False):
        raise ControlError(429, "INVOICE_LOOKUP_BUSY", "Đang tra cứu Bravo. Vui lòng thử lại sau ít giây.")
    try:
        report = _current(body.report_id)
        rows = read_invoice_period(report, body.month, document_number=body.document_number,
                                   document_serial=body.document_serial)
        result = _invoice_page(body, rows)
        _current(body.report_id)
        return result
    except ControlError as exc:
        if exc.code == "BUSINESS_REPORT_CHANGED":
            refresh.request_refresh(body.report_id)
        raise
    except Exception:
        raise ControlError(503, "INVOICE_LOOKUP_UNAVAILABLE",
                           "Chưa đọc được chi tiết từ Bravo. Bạn vẫn có thể xem số tổng hợp.") from None
    finally:
        _lookup_slot.release()


router.add_api_route("/invoices/search", search_invoices, methods=["POST"], route_class_override=_InvoiceRoute)


def _spec_report(body, store):
    if body.archive_revision is not None or body.year is not None:
        return archive.require_open(store, body.year, body.archive_revision, body.report_id)
    return _current(body.report_id)


def _spec_request(body, response, user, store):
    response.headers["Cache-Control"] = "no-store"
    if not _lookup_slot.acquire(blocking=False):
        raise ControlError(429, "INVOICE_LOOKUP_BUSY", "Đang tra cứu Bravo. Vui lòng thử lại sau ít giây.")
    try:
        report = _spec_report(body, store)
        try:
            rows = read_invoice_period(report, body.month, spec_details=True)
            filters = body if isinstance(body, SpecSearch) else body.view
            verified = specs.verified_rows(report, rows, body.month, body.mode,
                                           queue=filters.queue if filters else "spec")
        except ControlError as exc:
            if exc.code in {"BUSINESS_REPORT_CHANGED", "GOODS_SPEC_CHANGED"}:
                if body.archive_revision is not None:
                    raise ControlError(409, "BUSINESS_ARCHIVE_OUTDATED",
                                       "Bravo có thay đổi. Liên hệ quản trị viên để cập nhật hóa đơn năm này.") from None
                refresh.request_refresh(body.report_id)
            raise
        except Exception:
            raise ControlError(503, "INVOICE_LOOKUP_UNAVAILABLE",
                               "Chưa kiểm tra được chi tiết từ Bravo. Vui lòng thử lại.") from None
        if isinstance(body, SpecSearch):
            _spec_report(body, store)
            return specs.page(store, user, report["year"], verified, body, _PAGE_SIZE, body.spec_revision)
        # Serialize the final check and write with both active rollover and archive close.
        try:
            with refresh.report_lock(refresh.report_path()):
                _spec_report(body, store)
                saved = specs.save(store, user, report["year"], verified, body)
        except refresh.RefreshError:
            raise ControlError(409, "BUSINESS_REPORT_BUSY", "Đang cập nhật Bravo. Vui lòng thử lại.") from None
        public, revision = specs.project(store, report)
        # Reuse this request's verified rows for the next page, avoiding another annual SQL read.
        result = specs.page(store, user, report["year"], verified, body.view, _PAGE_SIZE) if body.view else None
        return dict(saved=saved, report=public, spec_revision=revision, result=result)
    finally:
        _lookup_slot.release()


def search_specs(body: SpecSearch, response: Response, user=Depends(_spec_editor), store=Depends(get_store)):
    return _spec_request(body, response, user, store)


def save_specs(body: SpecUpdate, response: Response, user=Depends(_spec_editor), store=Depends(get_store)):
    return _spec_request(body, response, user, store)


router.add_api_route("/goods/specs/search", search_specs, methods=["POST"], route_class_override=_InvoiceRoute)
router.add_api_route("/goods/specs", save_specs, methods=["POST"], route_class_override=_InvoiceRoute)


@router.get("/export")
def export_business(report_id: str = Query(pattern=r"^[a-f0-9]{64}$"),
                    year: int | None = Query(default=None, ge=1900, le=9999),
                    quarter: int | None = Query(default=None, ge=1, le=4),
                    mode: Literal["posted", "issued"] = "posted",
                    month: int = Query(default=0, ge=0, le=12), user=Depends(_reader),
                    spec_revision: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"),
                    store=Depends(get_store)):
    """Export exactly the source data being viewed, without a second SQL read."""
    report = _current(report_id, year, store)
    if quarter and (month or not quarter_available(report, quarter)):
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Chọn một quý có dữ liệu, không kèm bộ lọc tháng.")
    if month and month not in {m["month"] for m in report["months"]}:
        raise ControlError(422, "BUSINESS_INVALID_PERIOD", "Chưa có số liệu tháng đã chọn.")
    suffix = f"-Q{quarter}" if quarter else f"-{month:02d}" if month else ""
    filename = f'Bravo-{report["year"]}{suffix}-{mode}.xlsx'
    public, revision = specs.project(store, report)
    if spec_revision is not None and revision != spec_revision:
        raise ControlError(409, "GOODS_SPEC_CHANGED", "Quy cách đã thay đổi. Tải lại báo cáo trước khi xuất Excel.")
    payload = export_report(public, mode, month, quarter=quarter) if quarter else export_report(public, mode, month)
    return Response(payload,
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
