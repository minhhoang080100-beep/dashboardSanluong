"""Test the built business view with real ASGI calls, isolated temporary accounts.

Run after building frontend. Pass a private aggregate file via --report.
The browser is offline and no service, TOS or Bravo connection is needed.
"""
import argparse
from contextlib import contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.main import app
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


def test_views(client, first, second, viewer, channel, output):
    report = dashboard_report(load_report())
    net = sum(m["posted"]["net"] for m in report["months"])
    dist = (ROOT / "frontend/dist").resolve()
    errors, unexpected, exports = [], [], []

    def serve(route):
        request = route.request
        url = urlparse(request.url)
        if url.netloc == "dashboard.test":
            if url.path == "/api/auth/me" or url.path.startswith("/api/business/"):
                res = client.request(request.method, url.path, params=parse_qs(url.query), content=request.post_data_buffer,
                                     headers={k: v for k, v in request.headers.items() if k in ("authorization","content-type")})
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
            expect(page.locator(".biz-metric strong").first).to_have_text(f"{net:,}".replace(",", "."))
            return page

        def workbook(page, month, mode):
            with page.expect_download(timeout=15000) as event:
                page.get_by_role("button", name="Xuất Excel", exact=True).click()
            assert event.value.suggested_filename.endswith(".xlsx")
            assert exports[-1] == {"mode": [mode], "month": [str(month)], "report_id": [report["report_id"]]}
            with event.value.path().open("rb") as file:
                book = load_workbook(file, read_only=True, data_only=True)
                try:
                    selected = [m for m in report["months"] if not month or m["month"] == month]
                    assert book.sheetnames == [title for m in selected for title in
                                               (f"T{m['month']:02d}.{report['year']}", f"SL {m['month']:02d}")]
                    for m in selected:
                        sheet = book[f"T{m['month']:02d}.{report['year']}"]
                        cumulative = sum(p[mode]["net"] for p in report["months"] if p["month"] <= m["month"])
                        assert Decimal(str(sheet["G8"].value)) * 1000 == m[mode]["net"]
                        assert Decimal(str(sheet["L8"].value)) * 1000 == cumulative
                finally:
                    book.close()

        page = visit(first)
        expect(page.locator(".biz-head select option")).to_have_count(len(report["months"])+1)
        expect(page.locator(".biz-bars button")).to_have_count(len(report["months"]))
        expect(page.get_by_role("button", name="Đối chiếu", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Kỳ chưa có Excel", exact=True)).to_have_count(0)
        invoice_status = page.get_by_label("Trạng thái hóa đơn")
        expect(invoice_status).to_have_value("posted")
        expect(page.locator(".biz-metric span", has_text="Số chứng từ")).to_be_visible()
        snapshot(page, "doanh-thu")
        expect(page.locator('.top-nav a[href="#business"]')).to_have_attribute("aria-current","page")
        page.locator(".biz-bars button").first.click()
        assert page.locator(".biz-head select").input_value() == "1"
        page.locator(".biz-bars button").first.click()
        page.get_by_role("button", name="Theo mặt hàng", exact=True).click()
        with page.expect_download() as event:
            page.get_by_role("button", name="Xuất CSV").click()
        goods_csv = event.value.path().read_text(encoding="utf-8-sig")
        assert str(net) in goods_csv
        reviews = [m["posted"]["cargoReview"] for m in report["months"] if m["posted"].get("cargoReview")]
        for field, label in (("alias", "nhận diện theo mã ngoài danh mục"),
                             ("inferred", "suy ra từ mô tả hoặc mã dịch vụ"),
                             ("service", "dịch vụ không gắn mặt hàng")):
            count = sum(r[field]["lines"] for r in reviews)
            if count:
                phrase = f"{count:,}".replace(",", ".") + " dòng " + label
                expect(page.locator(".biz-note")).to_contain_text(phrase)
                assert phrase in goods_csv
        page.get_by_role("button", name="Theo trạng thái", exact=True).click()
        expect(page.locator(".biz-caption h2")).to_contain_text("Theo trạng thái")
        expect(page.locator(".biz-note")).to_contain_text("số hóa đơn điện tử")
        issued_groups = [v for m in report["months"] for v in m["issued"].get("invoiceStatuses", {}).values()]
        missing = sum(v["missingNumbers"] for v in issued_groups)
        matched = sum(v["matchingReferences"] for v in issued_groups)
        if missing > matched:
            count = f"{missing - matched:,}".replace(",", ".")
            expect(page.locator(".biz-note")).to_contain_text(f"Cần kiểm tra thêm {count} chứng từ")
        page.locator(".biz-caption").evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
        snapshot(page, "trang-thai-hoa-don")
        if any(m["posted"]["taxMismatch"] for m in report["months"]):
            expect(page.locator(".biz-warning")).to_contain_text("chứng từ lệch VAT")
        with page.expect_download() as event:
            page.get_by_role("button", name="Xuất CSV").click()
        status_csv = event.value.path().read_text(encoding="utf-8-sig")
        assert "Trống số HĐĐT" in status_csv and "số hóa đơn điện tử" in status_csv
        assert str(net) in status_csv
        invoice_status.select_option("issued")
        expected = sum(m["issued"]["net"] for m in report["months"])
        expect(page.locator(".biz-metric strong").first).to_have_text(f"{expected:,}".replace(",", "."))
        latest = report["months"][-1]
        page.locator(".biz-head select").select_option(str(latest["month"]))
        for mode in ("issued", "posted"):
            invoice_status.select_option(mode)
            expected = f"{latest[mode]['net']:,}".replace(",", ".")
            expect(page.locator(".biz-metric strong").first).to_have_text(expected)
            if latest[mode]["docs"]:
                expect(page.locator(".biz-scroll tfoot td").nth(3)).to_have_text(expected)
            expect(page.locator(".biz-warning")).to_have_count(int(latest[mode]["taxMismatch"] > 0))
            if mode == "issued":
                workbook(page, latest["month"], mode)
        page.locator(".biz-switch").get_by_role("button", name="Sản lượng", exact=True).click()
        expect(invoice_status).to_have_value("posted")
        expect(page.locator(".biz-metric span", has_text="Số chứng từ")).to_be_visible()
        expect(page.locator(".biz-head select")).to_have_value(str(latest["month"]))
        page.locator(".biz-head select").select_option("")
        page.get_by_role("button", name="Theo hóa đơn Bravo", exact=True).click()
        expect(page.locator(".biz-note").first).to_contain_text("Tấn dịch vụ")
        snapshot(page, "tan-hoa-don")
        if page.get_by_role("button", name="Xuất CSV").is_enabled():
            with page.expect_download() as event:
                page.get_by_role("button", name="Xuất CSV").click()
            content = event.value.path().read_text(encoding="utf-8-sig")
            assert "Tấn dịch vụ" in content
            if any(g.get("tonBreakdown") for m in report["months"] for g in m["posted"]["audit"]["goods"].values()):
                assert "Thiếu mặt hàng" in content
        for tab in ("Sản lượng", "Doanh thu", "Điều chỉnh"):
            page.locator(".biz-switch").get_by_role("button", name=tab).click()
            if tab != "Điều chỉnh":
                for selector in page.locator(".biz-block .biz-choice button").all():
                    selector.click()
                    expect(page.locator(".biz-caption h2")).to_contain_text(selector.inner_text())
                    for text in ("Đối chiếu", "Chênh gốc", "Excel trước VAT", "chưa có Excel"):
                        expect(page.locator(".biz-root")).not_to_contain_text(text)
            for width in (320,390,768,1100,1440):
                page.set_viewport_size({"width":width,"height":900})
                page.wait_for_function("""() => {
                  const main = document.querySelector('main')
                  return main.scrollWidth <= main.clientWidth+1 && document.documentElement.scrollWidth <= innerWidth
                }""", timeout=3000)
                if width==390 and tab=="Doanh thu":
                    snapshot(page,"mobile")
        snapshot(page,"dieu-chinh")
        form = page.locator(".biz-adj-form")
        form.locator("select").first.select_option("1")
        form.locator("select").last.select_option("002")
        form.locator("input").first.fill("1.200")
        form.locator("input").last.fill("-30")
        form.locator("input").nth(2).fill("QA-only")
        form.locator("textarea").fill("Kiểm tra duyệt hai người")
        form.locator('button[type=submit]').click()
        page.locator('dialog button[type=submit]').click()
        expect(page.locator(".biz-adj-success")).to_be_visible()
        expect(page.get_by_role("button", name="Duyệt", exact=True)).to_have_count(0)
        other = visit(second, classic=True)
        other.locator(".biz-switch").get_by_role("button",name="Điều chỉnh").click()
        other.get_by_role("button",name="Duyệt",exact=True).click()
        other.locator("dialog button[type=submit]").click()
        expect(other.locator(".biz-adj-success")).to_be_visible()
        page.get_by_role("button", name="Tải lại",exact=True).click()
        expect(page.locator(".biz-metric strong").nth(2)).to_have_text(f"{net+1200:,}".replace(",", "."))
        reader = visit(viewer)
        expect(reader.locator(".biz-switch").get_by_role("button",name="Điều chỉnh")).to_have_count(0)
        expect(reader.locator(".biz-metric strong").nth(2)).to_have_text(f"{net+1200:,}".replace(",", "."))
        assert "QA-only" not in reader.locator("body").inner_text()
        workbook(reader, 0, "posted")  # Export stays on the original invoice figures after approval.
        browser.close()
    assert not errors, errors
    assert not unexpected, unexpected
    print("OK business report, CSV, Excel, scope, signed adjustment and separate review", report["year"], len(report["months"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--channel")
    args = parser.parse_args()
    os.environ["DASHBOARD_BRAVO_REFRESH_MINUTES"] = "0"
    os.environ["DASHBOARD_BUSINESS_FILE"] = str(args.report.resolve(strict=True))
    with TemporaryDirectory() as folder, fixture(Path(folder)) as accounts:
        test_views(*accounts, args.channel, args.output)
