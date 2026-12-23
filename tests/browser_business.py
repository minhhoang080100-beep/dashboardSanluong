"""Test the built business view with real ASGI calls, isolated temporary accounts.

Run after building frontend. --report tests an aggregate-only snapshot and
must never request lines. --invoices uses only synthetic data, including
the read-through source. Both use an offline browser and an isolated store.
"""
import argparse
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.main import app
from backend import business_api, business_refresh
from backend.control_store import ControlStore
from backend.business_data import load_report
from backend.business_refresh import dashboard_report


def session(store, admin, name, role):
    user = store.create_user(admin, username=name, display_name=name, role=role,
                             terminals=["cua_lo", "ben_thuy"])
    return first_login(store, name, user)


def first_login(store, name, user):
    temporary = user["temporary_password"]
    token = store.login(name, temporary)["token"]
    return store.change_password(token, temporary, "Synthetic-password-2026!")


@contextmanager
def fixture(folder):
    store = ControlStore(folder / "control.sqlite3")
    first = first_login(store, "admin", store.bootstrap_admin())
    second = session(store, first["user"], "checker", "admin")
    viewer = session(store, first["user"], "businessuser", "viewer")
    os.environ["DASHBOARD_BUSINESS_READER_IDS"] = str(viewer["user"]["id"])
    app.state.control_store = store
    try:
        with TestClient(app) as client:
            yield client, first, second, viewer
    finally:
        del app.state.control_store


def formatted(value):
    return f"{value:,}".replace(",", ".")


@contextmanager
def synthetic_invoices(folder):
    # The first voucher has no electronic invoice number. Its other line
    # must still be visible after switching the classification to "all".
    def sales(*args, document=None, **kwargs):
        return [SimpleNamespace(
            doc=1 if i < 3 else 2, copies=1, booked=date(2026, 1, 2), invoice_status=1,
            subtotal=200 if i < 3 else 100, vat=16 if i < 3 else 8, gross=216 if i < 3 else 108,
            line=i, account="51131", category="002", amount=100, tax=8, qty=Decimal("1.25"),
            service=900, service_name=f"Dịch vụ thử {i}", uom="Tấn",
            invoice_number=None if i < 3 else "HD-TEST", matching_reference=int(i < 3),
            commodity=None if i == 1 else 34, cargo_name=None if i == 1 else "KALY",
            cargo_source=None, cargo_issue="unmatched" if i == 1 else None,
            document_match=document == ("76543", "QA/26") and i < 3,
            spec_document=("76543", "QA/26") if kwargs.get("spec_details") and i < 3 else None,
        ) for i in (1, 2, 3)]

    path = folder / "synthetic.json"
    data = business_refresh._aggregate_sales(sales(), 2026, 1, 1, "07:00 ngày 01/02/2026")
    data["spec_index"] = business_refresh.build_index(sales())
    path.write_text(json.dumps(data), encoding="utf-8")
    with patch.dict(os.environ, DASHBOARD_BUSINESS_FILE=str(path), BRAVO_SERVER="offline.invalid",
                    BRAVO_USER="mock", BRAVO_PASSWORD="mock"), \
            patch.object(business_refresh, "read_sales", sales), patch.object(business_api, "_PAGE_SIZE", 1):
        yield


def check_invoices(page, lookups, snapshot):
    page.locator(".biz-checks button", has_text="chưa rõ mặt hàng").click()
    page.locator(".biz-missing-lookup").click()
    panel = page.locator(".biz-invoices")
    kind, method = panel.locator("select").all()
    expect(kind).to_have_value("unknown")
    expect(method).to_have_value("invoice")
    method.select_option("document")
    serial = panel.get_by_label("Ký hiệu")
    number = panel.get_by_label("Số chứng từ Bravo")
    submit = panel.get_by_role("button", name="Tra cứu", exact=True)
    number.fill("00076543")
    submit.click()
    expect(panel.get_by_role("alert")).to_contain_text("Nhập ký hiệu")
    serial.fill("qa/26")
    number.fill("0000")
    submit.click()
    expect(panel.get_by_role("alert")).to_contain_text("nguyên dương")
    assert not lookups

    number.fill("00076543")
    services = panel.get_by_label("Mã dịch vụ", exact=True)
    services.fill("900,,871")
    submit.click()
    expect(panel.get_by_role("alert")).to_contain_text("mã dịch vụ")
    assert not lookups
    services.fill("900, 871")
    submit.click()
    lines = panel.locator("tbody")
    expect(lines).to_contain_text("Dịch vụ thử 1")
    expect(lines).to_contain_text("Trống số HĐĐT")
    expect(panel.get_by_role("status")).to_contain_text("1 dòng")
    assert len(lookups) == 1 and "number" not in lookups[0]
    assert lookups[0]["classification"] == "unknown"
    assert lookups[0]["service_ids"] == [900, 871]
    reference = lines.locator("th small b").inner_text()
    assert len(reference) == 12
    expect(lines).to_contain_text("Mã dịch vụ 900")
    assert lookups[0]["document_number"] == "00076543" and lookups[0]["document_serial"] == "QA/26"
    review = panel.get_by_label("Lý do cần kiểm tra")
    expect(review).to_have_value("all")
    expect(panel.locator(".inv-review")).to_contain_text("Trước VAT 100 đ")
    review.select_option("unmatched")
    expect(review).to_have_value("unmatched")
    assert lookups[-1]["review_group"] == "unmatched" and not lookups[-1]["revision"]
    submit.click()
    expect(review).to_have_value("unmatched")
    assert lookups[-1]["review_group"] == "unmatched"
    for width in (1440, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        panel.locator(".inv-review").evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth")
        snapshot(page, f"ly-do-{width}")
    kind.select_option("all")
    expect(services).to_have_value("")
    expect(lines).to_have_count(0)
    expect(review).to_have_count(0)
    submit.click()
    expect(panel.get_by_role("status")).to_contain_text("2 dòng")
    assert "review_group" not in lookups[-1]
    panel.get_by_role("button", name="Trang hóa đơn sau").click()
    expect(lines).to_contain_text("Dịch vụ thử 2")
    assert lookups[-1]["page"] == 2 and lookups[-1]["revision"]
    assert lookups[-1]["document_serial"] == "QA/26" and lookups[-1]["document_number"] == "00076543"
    for width in (1440, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        panel.scroll_into_view_if_needed()
        expect(submit).to_be_visible()
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth")
        snapshot(page, f"chung-tu-{width}")

    storage = page.evaluate("JSON.stringify([sessionStorage, localStorage])")
    for marker in ("00076543", "qa/26"):
        assert marker not in page.url.lower() and marker not in storage.lower()
    # A period may become unavailable between two searches. The stale
    # results must disappear and the server error should name this mode.
    page.route("**/api/business/invoices/search", lambda route: route.fulfill(
        status=422, json={"detail": {"message": "Kỳ không hợp lệ"}}), times=1)
    submit.click()
    expect(panel.get_by_role("alert")).to_contain_text("ký hiệu và số chứng từ Bravo")
    expect(lines).to_have_count(0)
    method.select_option("invoice")
    expect(panel.get_by_role("alert")).to_have_count(0)
    expect(serial).to_have_count(0)
    invoice = panel.get_by_label("Số hóa đơn điện tử")
    expect(invoice).to_have_value("")
    invoice.fill("bad!")
    with page.expect_response("**/api/business/invoices/search") as response:
        submit.click()
    assert response.value.status == 422
    expect(panel.get_by_role("alert")).to_contain_text("Kiểm tra kỳ báo cáo")
    invoice.fill("HD-TEST")
    submit.click()
    expect(lines).to_contain_text("Dịch vụ thử 3")
    assert lookups[-1]["number"] == "HD-TEST" and not lookups[-1]["revision"]
    assert "document_number" not in lookups[-1] and "document_serial" not in lookups[-1]
    method.select_option("line")
    ref = panel.get_by_label("Mã dòng", exact=True)
    ref.fill("123")
    submit.click()
    expect(panel.get_by_role("alert")).to_contain_text("12 ký tự")
    ref.fill(reference.lower())
    submit.click()
    expect(lines).to_contain_text("Dịch vụ thử 1")
    assert lookups[-1]["line_ref"] == reference and "number" not in lookups[-1]
    assert reference not in page.url and reference not in page.evaluate("JSON.stringify([sessionStorage, localStorage])")
    services.fill("871,1938")
    submit.click()
    expect(panel.get_by_role("status")).to_contain_text("Không có dòng phù hợp")
    expect(lines).to_have_count(0)
    method.select_option("document")
    expect(lines).to_have_count(0)
    expect(number).to_have_value("")
    expect(serial).to_have_value("")


def check_archive(admin, staff, snapshot):
    def prior_sales(year, last, first_month=1, **kw):
        assert year == 2025
        return [SimpleNamespace(
            doc=m, copies=1, booked=date(year, m, 5), invoice_status=1,
            subtotal=100, vat=8, gross=108, line=m, account="51131", category="002", amount=100, tax=8,
            qty=Decimal("1.25"), service=900, service_name="Bốc xếp thử", uom="Tấn", invoice_number=f"TEST-{m}",
            commodity=34, cargo_name="KALY", cargo_source=None, cargo_issue=None,
        ) for m in range(first_month, last + 1)]

    def select_prior(page):
        page.get_by_role("button", name="Tải lại", exact=True).click()
        page.locator('select[aria-label="Năm kinh doanh"]').select_option("2025")
        expect(page.locator(".biz-archive")).to_contain_text("Bản lưu năm 2025")

    section = admin.locator(".biz-archive")

    def action(label, count):
        section.get_by_role("button", name=label, exact=True).click()
        submit = section.locator("button[type=submit]")
        expect(submit).to_be_disabled()
        section.locator("input").fill("Thử nghiệm " + label)
        if count == 1:
            for width in (1440, 390, 320):
                admin.set_viewport_size({"width": width, "height": 960})
                section.scroll_into_view_if_needed()
                admin.evaluate("document.fonts.ready")
                admin.wait_for_function("""width => {
                    const el = document.querySelector('.biz-archive')
                    return innerWidth === width && el && el.scrollWidth <= el.clientWidth + 1
                        && document.documentElement.scrollWidth <= innerWidth
                }""", arg=width)
                assert section.evaluate("el => el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth")
                snapshot(admin, f"mo-lai-nam-{width}")
            admin.set_viewport_size({"width": 1440, "height": 960})
        submit.click()
        expect(section.locator("details p")).to_have_count(count)

    with patch.dict(os.environ, DASHBOARD_BRAVO_REFRESH_MINUTES="30"), \
            patch.object(business_api, "refresh_if_due", lambda current: (current, "current")), \
            patch.object(business_refresh, "read_sales", prior_sales):
        select_prior(admin)
        action("Mở lại năm", 1)
        expect(section).to_contain_text("Đang mở")
        action("Cập nhật hóa đơn", 2)
        select_prior(staff)
        expect(staff.locator(".biz-archive button")).to_have_count(0)
        staff.get_by_role("button", name="Bổ sung quy cách", exact=True).click()
        panel = staff.locator(".biz-specs")
        panel.get_by_role("button", name="Xem dòng hóa đơn").click()
        expect(panel.locator("article")).to_have_count(1)
        action("Chốt năm", 3)
        expect(section).to_contain_text("Đã chốt")
        staff.get_by_role("button", name="Tải lại", exact=True).click()
        expect(staff.locator(".biz-archive")).to_contain_text("Đã chốt")
        expect(staff.locator(".spec-entry")).to_have_count(0)


def test_views(client, first, second, viewer, channel, output, invoices=False):
    report = dashboard_report(load_report())
    net = sum(m["posted"]["net"] for m in report["months"])
    dist = (ROOT / "frontend/dist").resolve()
    errors, unexpected, exports, lookups = [], [], [], []

    def serve(route):
        request = route.request
        url = urlparse(request.url)
        if url.netloc == "dashboard.test":
            bell = url.path == "/api/plan-alerts" and request.method == "GET" and not url.query
            if bell or url.path == "/api/auth/me" or url.path.startswith("/api/business/"):
                if url.path == "/api/business/invoices/search":
                    assert request.method == "POST" and not url.query
                    lookups.append(request.post_data_json)
                res = client.request(request.method, url.path, params=parse_qs(url.query), content=request.post_data_buffer,
                                     headers={k: v for k, v in request.headers.items() if k in ("authorization","content-type")})
                if bell:
                    assert res.status_code == 200 and isinstance(res.json()["items"], list)
                if url.path == "/api/business/export":
                    exports.append(parse_qs(url.query))
                return route.fulfill(status=res.status_code, body=res.content, content_type=res.headers["content-type"])
            if not url.path.startswith("/api/"):
                file = (dist / (url.path.lstrip("/") or "index.html")).resolve()
                if file.is_relative_to(dist) and file.is_file():
                    return route.fulfill(path=file)
        unexpected.append(url.path)
        route.abort()

    def snapshot(page, name):
        if output:
            output.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=str(output/(name+".png")))

    with sync_playwright() as tool:
        browser = tool.chromium.launch(channel=channel, headless=True)

        def visit(account, classic=False):
            page = browser.new_page(viewport={"width":1440,"height":960}, reduced_motion="reduce", service_workers="block")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", serve)
            page.set_default_timeout(6000)
            page.add_init_script("sessionStorage.setItem('port-dashboard-session', " + json.dumps(account["token"]) + ")")
            page.goto("https://dashboard.test/" + ("classic.html" if classic else "") + "#business")
            expect(page.locator(".biz-metric strong").first).to_have_text(formatted(net))
            return page

        def workbook(page, month, mode, quarter=None):
            with page.expect_download(timeout=15000) as event:
                page.get_by_role("button", name="Xuất Excel", exact=True).click()
            assert event.value.suggested_filename.endswith(".xlsx")
            params = exports[-1].copy()
            if quarter:
                assert params.pop("quarter") == [str(quarter)]
            assert len(params.pop("spec_revision")[0]) == 64
            assert params == {"mode": [mode], "month": [str(month)], "report_id": [report["report_id"]]}
            with event.value.path().open("rb") as file:
                book = load_workbook(file, read_only=True, data_only=True)
                try:
                    selected = [m for m in report["months"] if not month or m["month"] == month]
                    if quarter:
                        selected = [m for m in selected if (m["month"]-1)//3+1 == quarter]
                    assert book.sheetnames == [title for m in selected for title in
                                               (f"T{m['month']:02d}.{report['year']}", f"SL {m['month']:02d}")] + ["DT mặt hàng"]
                    assert book["DT mặt hàng"]["E6"].value == sum(m[mode]["net"] for m in selected)
                    for m in selected:
                        sheet = book[f"T{m['month']:02d}.{report['year']}"]
                        cumulative = sum(p[mode]["net"] for p in report["months"] if p["month"] <= m["month"])
                        assert Decimal(str(sheet["G8"].value)) * 1000 == m[mode]["net"]
                        assert Decimal(str(sheet["L8"].value)) * 1000 == cumulative
                finally:
                    book.close()

        def tab(page, name):
            button = page.locator(".biz-switch").get_by_role("button", name=name, exact=True)
            button.click()
            expect(button).to_have_attribute("aria-pressed", "true")

        def csv(page):
            with page.expect_download() as event:
                page.get_by_role("button", name="Xuất CSV", exact=True).click()
            assert event.value.suggested_filename.endswith(".csv")
            return event.value.path().read_text(encoding="utf-8-sig")

        page = visit(first)
        if invoices:
            check_invoices(page, lookups, snapshot)
            reader = visit(viewer)
            tab(reader, "Hóa đơn")
            expect(reader.locator(".biz-invoices")).to_have_count(0)
            tab(reader, "Mặt hàng")
            expect(reader.locator(".spec-entry")).to_have_count(0)
            expect(reader.locator(".spec-confirm-entry")).to_have_count(0)
            employee = app.state.control_store.create_user(
                first["user"], username="staff", display_name="Nhân viên mẫu", role="viewer",
                terminals=["cua_lo", "ben_thuy"], business_spec_editor=True)
            staff = visit(first_login(app.state.control_store, "staff", employee))
            tab(staff, "Mặt hàng")
            staff.get_by_role("button", name="Bổ sung quy cách", exact=True).click()
            panel = staff.locator(".biz-specs")
            with patch.object(business_api, "_PAGE_SIZE", 20):
                panel.get_by_role("button", name="Xem dòng hóa đơn").click()
                expect(panel.locator("article")).to_have_count(2)
                expect(panel.locator("article").first).to_contain_text("CT QA/26 / 76543 · Dòng 2")
                expect(panel.locator("article").last).to_contain_text("Mã dòng")
                for width in (1440, 390, 320):
                    staff.set_viewport_size({"width":width,"height":960})
                    panel.scroll_into_view_if_needed()
                    expect(panel).to_be_visible()
                    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth")
                    snapshot(staff, f"quy-cach-{width}")
                staff.set_viewport_size({"width":1440,"height":960})
                panel.locator("article input").first.check()
                panel.locator("article input").last.check()
                panel.get_by_role("button", name="Bổ sung 2 dòng").click()
                dialog = staff.locator(".spec-dialog")
                expect(dialog).to_contain_text("CT QA/26 / 76543 · Dòng 2")
                dialog.locator("select").select_option("bag25")
                dialog.locator("input").fill("Phiếu giao hàng mẫu")
                expect(dialog).to_contain_text("Hàng bao")
                snapshot(staff, "quy-cach-nhap")
                dialog.get_by_role("button", name="Lưu quy cách").click()
                expect(panel.locator(".spec-success")).to_contain_text("Đã lưu 2 dòng")
                expect(panel.locator(".spec-toolbar")).to_contain_text("Không có dòng phù hợp")
                panel.locator(".spec-filters select").last.select_option("done")
                panel.get_by_role("button", name="Xem dòng hóa đơn").click()
                expect(panel.locator("article")).to_have_count(2)
                panel.locator("summary").first.click()
                expect(panel.locator("details").first).to_contain_text("Phiếu giao hàng mẫu")
                panel.get_by_role("button", name="Sửa", exact=True).last.click()
                dialog.locator("select").select_option("reset")
                dialog.get_by_role("button", name="Lưu quy cách").click()
                expect(panel.locator(".spec-success")).to_contain_text("Đã lưu 1 dòng")
                expect(panel.locator("article")).to_have_count(1)
                panel.get_by_role("button", name="Về bảng mặt hàng").click()
                expect(staff.locator(".spec-entry")).to_contain_text("1 dòng chờ xác nhận")
                expect(staff.locator("tbody tr", has_text="Hàng bao")).to_contain_text("100")
                workbook(staff, 0, "posted")
                assert "Hàng bao" in csv(staff)
                confirm = staff.locator(".spec-confirm-entry")
                expect(confirm).to_contain_text("1 dòng chưa xác định")
                confirm.get_by_role("button", name="Xác nhận mặt hàng").click()
                search = panel.get_by_role("button", name="Xem dòng hóa đơn")
                search.click()
                line = panel.locator("article.spec-missing-line")
                expect(line).to_have_count(1)
                expect(line).to_contain_text("CT QA/26 / 76543 · Dòng 1")
                expect(panel.locator(".spec-totals")).to_contain_text("Trước VAT 100 đ")
                from backend.bravo.invoices import line_key
                ref = line_key(SimpleNamespace(booked=date(2026, 1, 2), doc=1, line=1))[:12]
                expect(line).to_contain_text(ref.upper())
                panel.get_by_label("Mã dịch vụ").fill("900")
                panel.get_by_label("Mã dòng").fill(ref)
                search.click()
                expect(line).to_have_count(1)
                for width in (1440, 390, 320):
                    staff.set_viewport_size({"width": width, "height": 960})
                    panel.scroll_into_view_if_needed()
                    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth")
                    snapshot(staff, f"xac-nhan-{width}")
                line.get_by_role("button", name="Xác nhận", exact=True).click()
                save = dialog.get_by_role("button", name="Lưu xác nhận")
                expect(save).to_be_disabled()
                choices = dialog.locator("select")
                expect(choices.nth(1)).to_have_value("")
                choices.nth(1).select_option("Hàng rời")
                choices.nth(2).select_option("coal")
                expect(save).to_be_disabled()
                dialog.locator("input").fill("Bảng kê thử nghiệm")
                snapshot(staff, "xac-nhan-nhap")
                save.click()
                expect(panel.locator(".spec-success")).to_contain_text(ref.upper())
                expect(line).to_have_count(0)
                staff.set_viewport_size({"width": 1440, "height": 960})
                panel.get_by_role("button", name="Về bảng mặt hàng").click()
                expect(confirm).to_contain_text("Đã xác nhận 1 dòng")
                expect(staff.locator("tbody tr", has_text="Hàng rời")).to_contain_text("100")
                workbook(staff, 0, "posted")
                assert "Hàng rời" in csv(staff)
                confirm.get_by_role("button", name="Xác nhận mặt hàng").click()
                panel.get_by_label("Tình trạng").select_option("done")
                search.click()
                line.locator("summary").click()
                expect(line).to_contain_text("Bảng kê thử nghiệm")
                expect(line).to_contain_text("Nhân viên mẫu")
                line.get_by_role("button", name="Sửa", exact=True).click()
                choices.first.select_option("reset")
                dialog.locator("input").fill("Kiểm tra lại bảng kê")
                dialog.get_by_role("button", name="Hủy xác nhận").click()
                expect(panel.locator(".spec-success")).to_contain_text("Đang chờ xác nhận")
                panel.get_by_role("button", name="Về bảng mặt hàng").click()
                expect(confirm).to_contain_text("1 dòng chưa xác định")
            check_archive(page, staff, snapshot)
            browser.close()
            assert not errors, errors
            assert not unexpected, unexpected
            print("OK offline voucher search, POST, pagination, reset, validation, mobile, access")
            return
        period = page.locator('.biz-head select[aria-label="Kỳ báo cáo"]')
        invoice_status = page.locator('.biz-head select[aria-label="Trạng thái hóa đơn"]')
        heading = page.locator(".biz-caption h2")
        note = page.locator(".biz-evidence .biz-note")
        first_month = str(report["months"][0]["month"])
        expect(page.locator(".biz-switch button")).to_have_text(
            ["Tổng quan", "Doanh thu", "Tấn dịch vụ", "Mặt hàng", "Hóa đơn", "Điều chỉnh"])
        expect(page.locator(".biz-overview")).to_be_visible()
        expect(period.locator('option:not([value^=Q])')).to_have_count(len(report["months"]) + 1)
        expect(page.locator(".biz-bars button")).to_have_count(len(report["months"]))
        expect(page.get_by_role("button", name="Đối chiếu", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Kỳ chưa có Excel", exact=True)).to_have_count(0)
        expect(invoice_status).to_have_value("posted")
        expect(page.locator(".biz-metric span", has_text="Số chứng từ")).to_be_visible()
        snapshot(page, "tong-quan")
        if len(report["months"]) >= 6:
            period.select_option("Q2")
            expected = sum(m["posted"]["net"] for m in report["months"][3:6])
            expect(page.locator(".biz-metric strong").first).to_have_text(formatted(expected))
            expect(page.locator(".biz-bars button")).to_have_count(3)
            workbook(page, 0, "posted", quarter=2)
            snapshot(page, "quy-2")
            period.select_option("")
        expect(page.locator('.top-nav a[href="#business"]')).to_have_attribute("aria-current", "page")
        page.get_by_role("button", name="Tấn hóa đơn", exact=True).click()
        expect(page.locator(".biz-trend h3")).to_have_text("Tấn dịch vụ trên hóa đơn")
        page.locator(".biz-bars button").first.click()
        expect(period).to_have_value(first_month)
        expect(page.locator(".biz-metric strong").first).to_have_text(formatted(report["months"][0]["posted"]["net"]))
        page.locator(".biz-bars button").first.click()
        expect(period).to_have_value("")

        unknown = [(m["month"], m["posted"]["audit"]["goods"][""]) for m in report["months"]
                   if m["posted"]["audit"]["goods"].get("", {}).get("lines")]
        if unknown:
            missing_lines = sum(item["lines"] for _, item in unknown)
            missing_net = sum(item["net"] for _, item in unknown)
            issue = page.locator(".biz-checks button", has_text="dòng chưa rõ mặt hàng")
            expect(issue).to_contain_text(formatted(missing_lines) + " dòng chưa rõ mặt hàng")
            expect(issue).to_contain_text(formatted(missing_net))
            issue.click()
            expect(heading).to_contain_text("Mặt hàng chưa xác định theo tháng")
            expect(page.locator(".biz-scroll tbody tr")).to_have_count(len(unknown))
            expect(page.locator(".biz-scroll tfoot td").first).to_have_text(formatted(missing_lines))
            expect(page.locator(".biz-scroll tfoot td").nth(1)).to_have_text(formatted(missing_net))
            expect(page.locator(".biz-cell-link")).to_have_count(0)
            expect(page.locator(".biz-missing-access")).to_contain_text("kết nối trực tiếp với Bravo")
            expect(page.locator(".biz-missing-lookup")).to_have_count(0)
            assert str(missing_net) in csv(page)
            snapshot(page, "mat-hang-chua-xac-dinh")
            # A missing value differs from a recorded zero. Never allocate revenue to a unit.
            for month, entry in unknown:
                period.select_option(str(month))
                units = entry.get("tonByUnit") or {}
                summary = page.locator(".biz-missing")
                expect(summary.locator("dd")).to_have_count(len(units))
                for key, label in (("cl", "Cửa Lò (gồm Cầu 5)"), ("bt", "Bến Thủy"),
                                   ("vp", "Văn phòng"), ("other", "Thu nhập khác")):
                    if key in units:
                        amount = f"{units[key]:,.3f}".rstrip("0").rstrip(".").translate(str.maketrans(",.", ".,"))
                        expect(summary.locator("dl div").filter(has_text=label).locator("dd")).to_have_text(amount + " tấn")
                if not units:
                    expect(summary).to_contain_text("Chưa đủ dữ liệu")
            period.select_option("")
        tab(page, "Mặt hàng")
        expect(heading).to_contain_text("Theo nhóm hàng")
        primary = ["Hàng rời", "Hàng bao", "Hàng container", "Hàng sắt thép", "Hàng khác"]
        rows = page.locator(".biz-scroll tbody tr")
        assert [rows.nth(i).locator("th").inner_text() for i in range(5)] == primary
        page.locator(".biz-details").scroll_into_view_if_needed()
        snapshot(page, "doanh-thu-nhom")
        links = rows.locator(".biz-cell-link").filter(has_not_text="Chưa xác định mặt hàng")
        if links.count():
            group = links.first.inner_text()
            links.first.click()
            expect(heading).to_contain_text("Theo loại hàng · " + group)
            snapshot(page, "doanh-thu-loai")
            links.first.click()
            expect(heading).to_contain_text("Tên Bravo · " + group)
            assert "Loại hàng" in csv(page)
            page.set_viewport_size({"width": 390, "height": 850})
            expect(page.locator(".biz-goods-info")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            snapshot(page, "doanh-thu-nguon-mobile")
            page.get_by_role("button", name="Bỏ lọc").click()
            expect(heading).not_to_contain_text("Tên Bravo · " + group)
            page.set_viewport_size({"width": 1440, "height": 960})
            page.get_by_role("button", name="Theo nhóm hàng", exact=True).click()
        page.locator(".biz-evidence summary").click()
        goods_csv = csv(page)
        assert str(net) in goods_csv
        reviews = [m["posted"]["cargoReview"] for m in report["months"] if m["posted"].get("cargoReview")]
        for field, label in (("alias", "nhận diện theo mã ngoài danh mục"),
                             ("inferred", "suy ra từ mô tả hoặc mã dịch vụ"),
                             ("service", "dịch vụ không gắn mặt hàng")):
            count = sum(r[field]["lines"] for r in reviews)
            if count:
                phrase = f"{count:,}".replace(",", ".") + " dòng " + label
                expect(note).to_contain_text(phrase)
                assert phrase in goods_csv
        page.get_by_role("button", name="Cách phân loại", exact=True).click()
        expect(heading).to_contain_text("Căn cứ phân loại bổ sung")
        expect(page.locator(".biz-scroll tfoot")).to_have_count(0)
        if unknown:
            page.locator(".biz-cell-link").click()
            expect(heading).to_contain_text("Mặt hàng chưa xác định theo tháng")
        tab(page, "Hóa đơn")
        expect(heading).to_contain_text("Theo trạng thái")
        expect(page.locator(".biz-invoices")).to_contain_text("Chỉ có số tổng hợp")
        expect(page.locator(".inv-search")).to_have_count(0)
        page.locator(".biz-evidence summary").click()
        expect(note).to_contain_text("số hóa đơn điện tử")
        issued_groups = [v for m in report["months"] for v in m["issued"].get("invoiceStatuses", {}).values()]
        missing = sum(v["missingNumbers"] for v in issued_groups)
        matched = sum(v["matchingReferences"] for v in issued_groups)
        if any(m["issued"]["docs"] and not m["issued"].get("invoiceStatuses") for m in report["months"]):
            expect(page.locator(".biz-metric strong").last).to_have_text("—")
            expect(note).to_contain_text("chưa lưu chi tiết trạng thái")
        elif missing > matched:
            expect(note).to_contain_text(f"Cần kiểm tra thêm {formatted(missing - matched)} chứng từ")
        page.locator(".biz-caption").evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
        snapshot(page, "trang-thai-hoa-don")
        if any(m["posted"]["taxMismatch"] for m in report["months"]):
            expect(page.locator(".biz-warning")).to_contain_text("chứng từ lệch VAT")
        status_csv = csv(page)
        assert "Trống số HĐĐT" in status_csv and "số hóa đơn điện tử" in status_csv
        assert str(net) in status_csv
        invoice_status.select_option("issued")
        expected = sum(m["issued"]["net"] for m in report["months"])
        expect(page.locator(".biz-metric strong").first).to_have_text(formatted(expected))
        latest = report["months"][-1]
        period.select_option(str(latest["month"]))
        page.reload()
        expect(heading).to_contain_text("Theo trạng thái")
        expect(invoice_status).to_have_value("issued")
        expect(period).to_have_value(str(latest["month"]))
        for mode in ("issued", "posted"):
            invoice_status.select_option(mode)
            expected = formatted(latest[mode]["net"])
            expect(page.locator(".biz-metric strong").first).to_have_text(expected)
            if latest[mode]["docs"]:
                expect(page.locator(".biz-scroll tfoot td").nth(3)).to_have_text(expected)
            expect(page.locator(".biz-warning")).to_have_count(int(latest[mode]["taxMismatch"] > 0))
            if mode == "issued":
                workbook(page, latest["month"], mode)
        tab(page, "Tấn dịch vụ")
        expect(invoice_status).to_have_value("posted")
        expect(page.locator(".biz-metric span", has_text="Số chứng từ")).to_be_visible()
        expect(period).to_have_value(str(latest["month"]))
        period.select_option("")
        expect(page.locator(".biz-advice")).to_contain_text("Số tấn trên hóa đơn có thể lặp")
        page.locator(".biz-evidence summary").click()
        expect(note).to_contain_text("Không dùng tổng này làm sản lượng thông qua")
        snapshot(page, "tan-hoa-don")
        if page.get_by_role("button", name="Xuất CSV").is_enabled():
            content = csv(page)
            assert "Tấn dịch vụ" in content
            if any(g.get("tonBreakdown") for m in report["months"] for g in m["posted"]["audit"]["goods"].values()):
                assert "Thiếu mặt hàng" in content

        for name in ("Tổng quan", "Mặt hàng", "Hóa đơn", "Tấn dịch vụ", "Doanh thu", "Điều chỉnh"):
            tab(page, name)
            if name == "Doanh thu":
                snapshot(page, "doanh-thu")
            for selector in page.locator(".biz-details .biz-choice button").all():
                selector.click()
                label = selector.inner_text()
                expect(heading).to_contain_text({"Chưa xác định": "Mặt hàng chưa xác định theo tháng",
                                                "Cách phân loại": "Căn cứ phân loại bổ sung"}.get(label, label))
            for text in ("Đối chiếu", "Chênh gốc", "Excel trước VAT", "chưa có Excel"):
                expect(page.locator(".biz-root")).not_to_contain_text(text)
            for width in (320,390,768,1100,1440):
                page.set_viewport_size({"width":width,"height":900})
                page.wait_for_function("""() => {
                  const main = document.querySelector('main')
                  return main.scrollWidth <= main.clientWidth+1 && document.documentElement.scrollWidth <= innerWidth
                }""", timeout=3000)
                if width == 390 and name == "Doanh thu":
                    snapshot(page,"mobile")
        snapshot(page,"dieu-chinh")
        form = page.locator(".biz-adj-form")
        form.locator("select").first.select_option(first_month)
        form.locator("select").last.select_option("002")
        form.locator("input").first.fill("1.200")
        form.locator("input").nth(1).fill("-30")
        form.locator("input").nth(2).fill("QA-only")
        form.locator("textarea").fill("Kiểm tra duyệt hai người")
        form.locator('button[type=submit]').click()
        page.locator('dialog button[type=submit]').click()
        expect(page.locator(".biz-adj-success")).to_be_visible()
        expect(page.get_by_role("button", name="Duyệt", exact=True)).to_have_count(0)
        other = visit(second, classic=True)
        expect(other.locator(".biz-badge")).to_have_text("1")
        other.locator(".biz-checks button", has_text="điều chỉnh chờ duyệt").click()
        other.get_by_role("button",name="Duyệt",exact=True).click()
        other.locator("dialog button[type=submit]").click()
        expect(other.locator(".biz-adj-success")).to_be_visible()
        page.get_by_role("button", name="Tải lại",exact=True).click()
        expect(page.locator(".biz-metric strong").nth(2)).to_have_text(formatted(net + 1200))
        gross = net + sum(m["posted"]["vat"] for m in report["months"])
        expect(page.locator(".biz-metric strong").last).to_have_text(formatted(gross + 1200 - 30))
        reader = visit(viewer)
        expect(reader.locator(".biz-switch button")).to_have_count(5)
        expect(reader.locator(".biz-switch").get_by_role("button",name="Điều chỉnh")).to_have_count(0)
        expect(reader.locator(".biz-adj-root")).to_have_count(0)
        expect(reader.locator(".biz-correction")).to_contain_text(formatted(net + 1200))
        reader.get_by_role("button", name="Xem doanh thu").click()
        expect(reader.locator(".biz-metric strong").nth(2)).to_have_text(formatted(net + 1200))
        assert "QA-only" not in reader.locator("body").inner_text()
        workbook(reader, 0, "posted")  # Export stays on the original invoice figures after approval.
        reader.locator('.biz-head select[aria-label="Trạng thái hóa đơn"]').select_option("issued")
        expect(reader.locator(".biz-metric span", has_text="Sau duyệt trước VAT")).to_have_count(0)
        issued_net = sum(m["issued"]["net"] for m in report["months"])
        expect(reader.locator(".biz-metric strong").first).to_have_text(formatted(issued_net))
        tab(reader, "Hóa đơn")
        expect(reader.locator(".biz-invoices")).to_have_count(0)
        expect(reader.locator('.biz-head select[aria-label="Trạng thái hóa đơn"]')).to_have_value("issued")
        tab(reader, "Mặt hàng")
        reader.locator(".biz-details").get_by_role("button", name="Chưa xác định", exact=True).click()
        expect(reader.locator(".biz-cell-link")).to_have_count(0)
        expect(reader.locator(".biz-missing-lookup")).to_have_count(0)
        if any(m["issued"]["audit"]["goods"].get("", {}).get("lines") for m in report["months"]):
            expect(reader.locator(".biz-missing-access")).to_contain_text("liên hệ quản trị viên")
        browser.close()
    assert not errors, errors
    assert not unexpected, unexpected
    assert not lookups, "Aggregate-only backend must not receive detail requests"
    print("OK business navigation, CSV, Excel, permissions, corrections, aggregate-only backend",
          report["year"], len(report["months"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--report", type=Path)
    source.add_argument("--invoices", action="store_true", help="Use synthetic invoice and voucher lines")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--channel")
    args = parser.parse_args()
    os.environ["DASHBOARD_BRAVO_REFRESH_MINUTES"] = "0"
    with TemporaryDirectory() as folder, fixture(Path(folder)) as accounts:
        if args.invoices:
            with synthetic_invoices(Path(folder)):
                test_views(*accounts, args.channel, args.output, invoices=True)
        else:
            os.environ["DASHBOARD_BUSINESS_FILE"] = str(args.report.resolve(strict=True))
            os.environ["BRAVO_SERVER"] = ""
            test_views(*accounts, args.channel, args.output)
